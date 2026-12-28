"""Find the code and data of one build of an executable in another build of it.

Both builds come from nearly the same source, so most functions differ only in the
addresses inside them. `Image` disassembles an executable and takes those addresses out;
`Match` pairs the functions, and every paired function then says where the addresses it
uses have gone. Used by port_addresses.py. Needs `pip install pefile capstone`.
"""

import bisect
import re
import struct
from collections import defaultdict
from difflib import SequenceMatcher

import capstone
import pefile

NUMBER = re.compile(r"([+-] )?(?<![\w*])(?:0x[0-9a-f]+|\d+)\b")
RIP = re.compile(r"\[rip ([+-]) (0x[0-9a-f]+|\d+)\]")
# An address counted from the image base, as switch tables use it: two registers and a number.
INDEXED = re.compile(r"(\[\w+ \+ \w+(?:\*\d)? \+ )(0x[0-9a-f]{4,})\]")
FIELD = re.compile(r"\[(\w+)(?: \+ \w+(?:\*\d)?)? \+ (0x[0-9a-f]+)\]")
STACK = {"rsp", "rbp"}
NAME = -1  # stands for the name of a class among the functions that say where something is
FEW = 5  # instructions; a shorter function says too little about itself


class Names:
    """Numbers for instruction texts, the same for both images."""

    def __init__(self):
        self.ids: dict[str, int] = {}
        self.texts: list[str] = []
        self.loose: list[int] = []  # the text with every number taken out

    def id(self, text: str) -> int:
        known = self.ids.get(text)
        if known is None:
            known = self.ids[text] = len(self.texts)
            self.texts.append(text)
            self.loose.append(known)
            bare = NUMBER.sub("+ #", text)
            if bare != text:
                self.loose[known] = self.id(bare)
        return known


class Function:
    __slots__ = ("end", "starts", "tokens", "refs", "shape")

    def __init__(self, end, starts, tokens, refs, shape):
        self.end = end
        self.starts = starts  # address of each instruction
        self.tokens = tokens  # each instruction without its layout addresses
        self.refs = refs  # instruction number -> the address it uses
        self.shape = shape  # the tokens without any number


class Image:
    def __init__(self, path, names: Names):
        pe = pefile.PE(str(path), fast_load=True)
        self.key = pe.FILE_HEADER.TimeDateStamp, pe.OPTIONAL_HEADER.SizeOfImage
        self.base = pe.OPTIONAL_HEADER.ImageBase
        sections = {s.Name.rstrip(b"\0").decode(): s for s in pe.sections}
        text = sections[".text"]
        if text.get_entropy() > 7.5:
            raise SystemExit(f"{path}: the code is encrypted (SteamStub); give a decrypted copy")
        self.mem = pe.get_memory_mapped_image().ljust(self.key[1], b"\0")
        self.text = text.VirtualAddress, text.VirtualAddress + text.Misc_VirtualSize
        self.pointers = self._pointers(sections[".reloc"])
        self.functions: dict[int, Function] = {}
        self._disassemble(sections[".pdata"], names)
        self.order = sorted(self.functions)
        self.classes = self._classes()

    def u32(self, rva: int) -> int:
        return struct.unpack_from("<I", self.mem, rva)[0]

    def _classes(self) -> dict[tuple[bytes, int], list[int]]:
        """The vtables by the class name that the compiler keeps in front of them."""
        found = defaultdict(list)
        for at, to in self.pointers.items():
            if self.in_text(to) or not 0 < to < self.key[1] - 24:
                continue
            if self.u32(to) == 1 and self.u32(to + 20) == to:
                name = self.u32(to + 12) + 16
                text = self.mem[name : self.mem.index(b"\0", name)]
                if text.startswith(b".?A"):
                    found[text, self.u32(to + 4)].append(at + 8)
        return found

    def in_text(self, rva: int) -> bool:
        return self.text[0] <= rva < self.text[1]

    def _pointers(self, section) -> dict[int, int]:
        """Every pointer in the file's data: where it is -> where it leads."""
        found, at = {}, section.VirtualAddress
        end = at + section.Misc_VirtualSize
        while at + 8 <= end:
            page, size = struct.unpack_from("<II", self.mem, at)
            if size < 8:
                break
            for entry in struct.unpack_from(f"<{(size - 8) // 2}H", self.mem, at + 8):
                if entry >> 12 == 10:
                    rva = page + (entry & 0xFFF)
                    found[rva] = struct.unpack_from("<Q", self.mem, rva)[0] - self.base
            at += size
        return found

    def _disassemble(self, pdata, names: Names):
        ends: dict[int, int] = {}
        chained = []
        for at in range(pdata.VirtualAddress,
                        pdata.VirtualAddress + pdata.Misc_VirtualSize - 11, 12):
            start, end, unwind = struct.unpack_from("<III", self.mem, at)
            if start:
                if self.mem[unwind] >> 3 & 4:  # goes on from another entry
                    chained.append((start, end))
                else:
                    ends[start] = end
        by_end = {end: start for start, end in ends.items()}
        for start, end in sorted(chained):
            parent = by_end.pop(start, None)
            if parent is None:
                parent = start
            ends[parent] = end
            by_end[end] = parent
        decoder = capstone.Cs(capstone.CS_ARCH_X86, capstone.CS_MODE_64)
        listed = sorted(ends)

        def decode(start, end):
            function = self._function(decoder, names, start, end)
            if function.tokens:
                self.functions[start] = function

        for start in listed:
            decode(start, ends[start])
        # Functions that use no stack are not listed. Something calls them or points at them.
        used = set(self.pointers.values())
        for function in self.functions.values():
            used.update(function.refs.values())
        inside = [(s, ends[s]) for s in listed]
        leaves = []
        for rva in used:
            i = bisect.bisect_right(inside, (rva, 1 << 40)) - 1
            if self.in_text(rva) and rva % 16 == 0 and (i < 0 or rva >= inside[i][1]):
                leaves.append(rva)
        limits = sorted([*listed, *leaves, self.text[1]])
        for rva in sorted(leaves):
            decode(rva, limits[bisect.bisect_right(limits, rva)])

    def _function(self, decoder, names, start, end) -> Function:
        code = list(decoder.disasm_lite(self.mem[start:end], start))
        uses_base = any(op == "lea" and "[rip - " in args and rip_target(at, size, args) == 0
                        for at, size, op, args in code)
        if uses_base:  # tables of a switch stand behind the code
            for at, _, _, args in code:
                if at >= end:
                    break
                if (m := INDEXED.search(args)) and at < int(m[2], 16) < end:
                    end = int(m[2], 16)
        starts, tokens, refs = [], [], {}
        for at, size, op, args in code:
            if at >= end or op == "int3":
                break
            if "[rip " in args:
                refs[len(tokens)] = rip_target(at, size, args)
                args = RIP.sub("[rip]", args)
            elif op[0] == "j" or op == "call":
                if args.startswith("0x"):
                    target = int(args, 16)
                    if start <= target < end:
                        args = "inside"
                    else:
                        refs[len(tokens)] = target
                        args = "outside"
            elif uses_base and (m := INDEXED.search(args)):
                refs[len(tokens)] = int(m[2], 16)
                args = INDEXED.sub(r"\1base]", args)
            starts.append(at)
            tokens.append(names.id(f"{op} {args}"))
        nop = names.id("nop ")
        while tokens and tokens[-1] == nop:
            tokens.pop()
            starts.pop()
        refs = {i: to for i, to in refs.items() if i < len(tokens) and 0 < to < self.key[1]}
        shape = tuple(names.loose[t] for t in tokens)
        return Function(end, starts, tuple(tokens), refs, shape)

    def owner(self, rva: int) -> int | None:
        """The function that contains an address."""
        i = bisect.bisect_right(self.order, rva) - 1
        if i < 0 or rva >= self.functions[self.order[i]].end:
            return None
        return self.order[i]


def rip_target(at: int, size: int, args: str) -> int:
    m = RIP.search(args)
    if m is None:
        return -1
    return at + size + (1 if m[1] == "+" else -1) * int(m[2], 0)


def aligned(old: Function, new: Function) -> list[tuple[int, int]]:
    """The numbers of the instructions that belong together."""
    a, b = old.shape, new.shape
    if a == b:
        return [(i, i) for i in range(len(a))]
    head = 0
    while head < min(len(a), len(b)) and a[head] == b[head]:
        head += 1
    tail = 0
    while tail < min(len(a), len(b)) - head and a[-1 - tail] == b[-1 - tail]:
        tail += 1
    pairs = [(i, i) for i in range(head)]
    middle = SequenceMatcher(None, a[head : len(a) - tail], b[head : len(b) - tail], False)
    pairs += [(head + x + i, head + y + i)
              for x, y, n in middle.get_matching_blocks() for i in range(n)]
    pairs += [(len(a) - i, len(b) - i) for i in range(tail, 0, -1)]
    return pairs


class Match:
    def __init__(self, old: Image, new: Image):
        self.old, self.new = old, new
        self.to: dict[int, int] = {}  # paired functions, old -> new
        self.back: dict[int, int] = {}
        self.pairs: dict[int, list[tuple[int, int]]] = {}  # of instructions, by old function
        # old address -> new address -> the old functions that say so
        self.votes = defaultdict(lambda: defaultdict(set))
        self._unique("tokens", FEW)
        self._unique("shape", 3 * FEW)
        self._vtables()
        self._spread()

    def _pair(self, a: int, b: int, pairs=None):
        self.to[a], self.back[b] = b, a
        old, new = self.old.functions[a], self.new.functions[b]
        self.pairs[a] = pairs = pairs or aligned(old, new)
        for i, j in pairs:
            if i in old.refs and j in new.refs:
                self.votes[old.refs[i]][new.refs[j]].add(a)

    def _unique(self, key: str, least: int):
        """Pair the functions whose code there is once in each build."""
        sides = []
        for image, done in ((self.old, self.to), (self.new, self.back)):
            found = defaultdict(list)
            for start, function in image.functions.items():
                if start not in done and len(function.tokens) >= least:
                    found[getattr(function, key)].append(start)
            sides.append(found)
        for code, starts in sides[0].items():
            others = sides[1].get(code, ())
            if len(starts) == len(others) == 1:
                self._pair(starts[0], others[0])

    def _vtables(self):
        """A class with one vtable in each build says where that is and what it holds."""
        heads = {at for tables in self.old.classes.values() for at in tables}
        for name, tables in self.old.classes.items():
            others = self.new.classes.get(name, ())
            if len(tables) != 1 or len(others) != 1:
                continue
            a, b = tables[0], others[0]
            self.votes[a][b].add(NAME)
            slot = 0
            while slot == 0 or a + slot not in heads:
                x, y = self.old.pointers.get(a + slot), self.new.pointers.get(b + slot)
                if x is None or y is None or not (self.old.in_text(x) and self.new.in_text(y)):
                    break
                self.votes[x][y].add(a)
                slot += 8

    def _spread(self):
        """Pair what paired functions call, and what stands alone between two of them."""
        fresh = True
        while fresh:
            fresh = False
            for a in self.old.order:
                if a in self.to:
                    continue
                for b in (self.favourite(a), self.between(a)):
                    if b is None or b in self.back or b not in self.new.functions:
                        continue
                    pairs = aligned(self.old.functions[a], self.new.functions[b])
                    if self.likeness(a, b, pairs) >= 0.5:
                        self._pair(a, b, pairs)
                        fresh = True
                        break

    def likeness(self, a: int, b: int, pairs=None) -> float:
        if pairs is None:
            pairs = self.pairs[a]
        return 2 * len(pairs) / (len(self.old.functions[a].tokens)
                                 + len(self.new.functions[b].tokens))

    def favourite(self, rva: int) -> int | None:
        """Where nearly all functions that use an address say it has gone."""
        votes = self.votes.get(rva)
        if not votes:
            return None
        best = max(votes, key=lambda to: len(votes[to]))
        return best if len(votes[best]) >= 0.75 * sum(map(len, votes.values())) else None

    def agreed(self, votes: dict[int, set[int]], to: int) -> bool:
        """Whether all say `to`; of many, one in twenty may have been paired wrongly."""
        yes = len(votes.get(to, ()))
        no = sum(map(len, votes.values())) - yes
        return yes > 0 and (no == 0 or yes >= 20 and no <= yes / 20)

    def sure(self, a: int) -> bool:
        """Two things that know nothing of each other must speak for a pair: the code, and
        either what uses it or its place between its neighbours. Code alone is not enough,
        because classes made from one template swap roles when a size changes."""
        b = self.to[a]
        votes = self.votes.get(a, {})
        placed = self.agreed(votes, b) or not votes and self.between(a) == b
        return placed and self.likeness(a, b) >= 0.8

    def between(self, a: int) -> int | None:
        """The function that stands between the partners of both neighbours."""
        i = bisect.bisect_left(self.old.order, a)
        if not 0 < i < len(self.old.order) - 1:
            return None
        before, after = (self.to.get(self.old.order[i + d]) for d in (-1, 1))
        if before is None or after is None:
            return None
        j = bisect.bisect_left(self.new.order, before)
        if j + 2 < len(self.new.order) and self.new.order[j + 2] == after:
            return self.new.order[j + 1]
        return None
