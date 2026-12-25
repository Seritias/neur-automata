"""Print one line of text for each thing said in the raw audio on standard input.

The audio is 16 kHz mono, signed 16-bit little-endian. Needs `sherpa-onnx` and `numpy`, and a
folder containing `silero_vad.onnx` and `sherpa-onnx-nemo-parakeet-tdt-0.6b-v2-int8/` from
https://github.com/k2-fsa/sherpa-onnx/releases/tag/asr-models.
"""

import argparse
import sys
from pathlib import Path

import numpy as np
import sherpa_onnx

RATE = 16000
WINDOW = 512  # samples that the voice detector takes at a time
LEAD = RATE * 4 // 10  # samples from before the detected start, or the first word is cut
KEEP = RATE * 30  # more than the longest sentence and the silence after it
MODEL = "sherpa-onnx-nemo-parakeet-tdt-0.6b-v2-int8"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("models", type=Path, help="Folder with the two models")
    parser.add_argument(
        "--silence", type=float, default=0.5, help="Seconds of silence that end a sentence"
    )
    parser.add_argument("--threads", type=int, default=2, help="CPU threads for the recogniser")
    args = parser.parse_args()

    folder = args.models / MODEL
    recogniser = sherpa_onnx.OfflineRecognizer.from_transducer(
        encoder=str(folder / "encoder.int8.onnx"),
        decoder=str(folder / "decoder.int8.onnx"),
        joiner=str(folder / "joiner.int8.onnx"),
        tokens=str(folder / "tokens.txt"),
        num_threads=args.threads,
        model_type="nemo_transducer",
    )
    config = sherpa_onnx.VadModelConfig()
    config.silero_vad.model = str(args.models / "silero_vad.onnx")
    config.silero_vad.min_silence_duration = args.silence
    config.silero_vad.max_speech_duration = 15
    config.sample_rate = RATE
    detector = sherpa_onnx.VoiceActivityDetector(config, buffer_size_in_seconds=60)
    print("Listening.", file=sys.stderr, flush=True)

    recent = np.zeros(LEAD, np.float32)
    end = 0  # position in the stream of the end of `recent`
    while len(raw := sys.stdin.buffer.read(2 * WINDOW)) == 2 * WINDOW:
        window = np.frombuffer(raw, "<i2").astype(np.float32) / 32768
        recent = np.concatenate((recent, window))[-KEEP:]
        end += WINDOW
        detector.accept_waveform(window)
        while not detector.empty():
            speech = detector.front
            start = speech.start - LEAD - end  # counted back from the end
            sentence = recent[max(start, -len(recent)):][:LEAD + len(speech.samples)]
            detector.pop()
            stream = recogniser.create_stream()
            stream.accept_waveform(RATE, sentence)
            recogniser.decode_stream(stream)
            if text := stream.result.text.strip():
                print(text, flush=True)


if __name__ == "__main__":
    main()
