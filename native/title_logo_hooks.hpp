// The title screen's logo in the running game: "NeuR" while the bridge is connected,
// the game's own otherwise. dinput8.cpp includes it once, after its memory helpers;
// title_logo.hpp holds what can be tested without the game.
#include "title_logo_neuro.hpp"

namespace logo {

// What the game reads a texture from: a DDS file in memory. With `described` set the
// format comes from `description`, otherwise from the file's header.
struct Source {
  uintptr_t description{};
  const uint8_t *data{};
  uint32_t size{};
  uint32_t other[5]{};
  int32_t described{};
  uint32_t rest{};
};
static_assert(offsetof(Source, data) == 8 && offsetof(Source, size) == 0x10 &&
              offsetof(Source, described) == 0x28 && sizeof(Source) == 0x30);
// The game's texture object. The views at `views` are its Direct3D resources; the second
// is the shader view that it draws with.
inline constexpr size_t texture_size = 0x100, texture_views = 0x68;

// Of a draw: the thing drawn. Of that: its material, the numbers that the shader reads, and
// the first texture, behind a holder. `greyness` is how much of a picture's colours the
// shader takes away; everything on the title screen has 1.
inline constexpr size_t draw_thing = 0x10, thing_material = 0x58, thing_matrix = 0x88,
                        thing_numbers = 0x98, thing_texture = 0xd8, holder_texture = 0x8,
                        material_greyness = 0x70, numbers_greyness = 0x24;
// Of an object: how it is layered, and its view, which has the flat screen's width and
// height. Of a command: its place, the order in the low 16 bits and the pass in the next 8;
// the game draws lower ones first.
// The line under the logo is `on_top`: in a pass after the logo's, with a flat camera.
inline constexpr size_t object_layering = 0x8e, object_view = 0x60, view_size = 0xb4,
                        command_place = 0x20;
inline constexpr int16_t on_top = -3;

using Create = uint64_t(WINAPI *)(void *device, void *texture, const Source *);
using Destroy = void *(WINAPI *)(void *views);
using Fill = uint64_t(WINAPI *)(void *draw);
using Place = uint64_t(WINAPI *)(void *object, void *command, void *, void *thing, void *,
                                 void *);
static Create original_create{};
static Destroy original_destroy{};
static Fill original_fill{};
static Place original_place{};

// IUnknown. Its header also declares the DLL functions that dinput8.cpp exports.
struct View {
  virtual HRESULT WINAPI QueryInterface(const GUID &, void **) = 0;
  virtual ULONG WINAPI AddRef() = 0;
  virtual ULONG WINAPI Release() = 0;
};

struct Loaded {
  void *texture;
  void *views;
  neur::logo::Layer layer;
  View *own; // the game's view, held so that it can be put back
};
// The game destroys a texture from within a failed create.
static std::recursive_mutex mutex;
static std::vector<Loaded> loaded;                              // under mutex
static neur::logo::Layers images;                               // under mutex, until drawn
static std::array<View *, neur::logo::layer_count> drawn{}; // under mutex, kept for good
static bool connected{}, finished{}, reported{}; // under mutex; finished: drawn, or given up
static uint64_t installed_ms{};
// The textures that show a new picture, for the thread that draws; none
// while the game has the logo unloaded.
struct Coloured {
  std::atomic<uintptr_t> texture{};
  std::atomic<neur::logo::Layer> layer{};
};
static std::array<Coloured, 2 * neur::logo::layer_count> coloured{};
static std::atomic<bool> any_coloured{};
// The lowest place of the logo's picture, which the glitches draw once more; 0 until known.
static std::atomic<uint32_t> picture_place{};
static std::array<std::atomic<float>, 12> picture_matrix{};

static void **view_slot(void *views) { return static_cast<void **>(views) + 1; }

// Under mutex.
static void note_coloured() {
  size_t count{};
  if (connected)
    for (const auto &texture : loaded)
      if (drawn[size_t(texture.layer)] && count < coloured.size()) {
        coloured[count].layer = texture.layer;
        coloured[count++].texture = reinterpret_cast<uintptr_t>(texture.texture);
      }
  any_coloured = count > 0;
  if (!count)
    picture_place = 0;
  while (count < coloured.size())
    coloured[count++].texture = 0;
}
// Under mutex. Leaves a slot alone that holds anything else than the two views.
static void show(const Loaded &texture) {
  auto *made = drawn[size_t(texture.layer)];
  if (!made)
    return;
  void *now{};
  auto *wanted = connected ? made : texture.own;
  if (!read_at(reinterpret_cast<uintptr_t>(view_slot(texture.views)), now) || now == wanted ||
      (now != made && now != texture.own))
    return;
  wanted->AddRef();
  static_cast<View *>(InterlockedExchangePointer(view_slot(texture.views), wanted))
      ->Release();
}

// Under mutex.
static void show_all() {
  std::ranges::for_each(loaded, show);
  note_coloured();
}

static View *make_view(void *device, const Source &like, const neur::logo::Image &image) {
  const auto dds = neur::logo::encode_dds(image);
  Source source = like;
  source.data = dds.data();
  source.size = static_cast<uint32_t>(dds.size());
  source.described = 0;
  alignas(16) std::array<uint8_t, texture_size> texture{};
  void *views{};
  if (!original_create(device, texture.data(), &source))
    return nullptr;
  memcpy(&views, &texture[texture_views], sizeof(views));
  if (!views)
    return nullptr;
  auto *view = static_cast<View *>(*view_slot(views));
  if (view)
    view->AddRef();
  original_destroy(views);
  return view;
}
// Under mutex, once every texture has been seen.
static void draw(void *device, const Source &like) {
  finished = true;
  const auto start = now_ms();
  const auto pictures = neur::logo::redraw(images, neur::logo::neuro);
  images = {};
  std::array<View *, neur::logo::layer_count> made{};
  for (size_t i = 0; i < made.size(); ++i)
    if (!(made[i] = make_view(device, like, pictures[i]))) {
      for (auto *view : made)
        if (view)
          view->Release();
      log_line("title logo left alone: the game refused a new texture");
      return;
    }
  drawn = made;
  log_line("title logo drawn in " + std::to_string(now_ms() - start) + " ms");
}

static void seen(void *device, void *texture, const Source &source) {
  std::array<uint8_t, neur::logo::dds_header> header{};
  const auto data = reinterpret_cast<uintptr_t>(source.data);
  if (source.size < header.size() ||
      !read_bytes(data, header.data(), header.size()) || !neur::logo::may_be_layer(header))
    return;
  std::vector<uint8_t> dds(source.size);
  if (!read_bytes(data, dds.data(), dds.size()))
    return;
  const auto layer = neur::logo::identify(dds);
  void *views{}, *view{};
  if (!layer ||
      !read_at(reinterpret_cast<uintptr_t>(texture) + texture_views, views) || !views ||
      !read_at(reinterpret_cast<uintptr_t>(view_slot(views)), view) || !view)
    return;
  std::lock_guard<std::recursive_mutex> lock(mutex);
  auto *own = static_cast<View *>(view);
  own->AddRef();
  loaded.push_back({texture, views, *layer, own});
  if (!finished) {
    const auto &as = neur::logo::textures[size_t(*layer)];
    images[size_t(*layer)] =
        neur::logo::decode(neur::logo::layer_pixels(dds, as), as.width, as.height);
    if (std::ranges::none_of(images, [](const auto &image) { return image.pixels.empty(); }))
      draw(device, source);
  }
  show_all();
}

static uint64_t WINAPI create_hook(void *device, void *texture, const Source *source) {
  const auto result = original_create(device, texture, source);
  try {
    Source copy;
    if (result && read_at(reinterpret_cast<uintptr_t>(source), copy))
      seen(device, texture, copy);
  } catch (...) {
    note_hook_error("title logo");
  }
  return result;
}
static void *WINAPI destroy_hook(void *views) {
  {
    std::lock_guard<std::recursive_mutex> lock(mutex);
    std::erase_if(loaded, [&](const Loaded &texture) {
      if (texture.views != views)
        return false;
      texture.own->Release();
      return true;
    });
    note_coloured();
  }
  return original_destroy(views);
}

// These two run after the game's function, which has read all this itself except the holder.
template <class T> static T part(const void *base, size_t offset) {
  T value;
  memcpy(&value, static_cast<const char *>(base) + offset, sizeof(value));
  return value;
}
// The layer whose new picture a thing of the title screen shows. Its greyness, the cheap
// test, comes first.
static std::optional<neur::logo::Layer> new_layer(const void *thing) {
  const auto *material = part<const void *>(thing, thing_material);
  uintptr_t texture{};
  if (!material || part<float>(material, material_greyness) == 0 ||
      !read_at(part<uintptr_t>(thing, thing_texture) + holder_texture, texture) || !texture)
    return {};
  for (const auto &own : coloured)
    if (own.texture == texture)
      return own.layer;
  return {};
}
static void keep_colours(void *draw) {
  const auto *thing = part<const void *>(draw, draw_thing);
  auto *numbers = part<char *>(thing, thing_numbers);
  constexpr float none = 0;
  if (numbers && new_layer(thing))
    memcpy(numbers + numbers_greyness, &none, sizeof(none));
}
// The game draws the line under the logo last, and it would cut through what hangs below.
static void put_line_behind(const void *object, void *command, const void *thing) {
  auto *place = static_cast<char *>(command) + command_place;
  auto *matrix = part<char *>(thing, thing_matrix);
  uint32_t value = part<uint32_t>(place, 0);
  if (!matrix)
    return;
  if (part<int16_t>(object, object_layering) != on_top) {
    value &= 0xffffff;
    if (new_layer(thing) != neur::logo::Layer::picture ||
        (picture_place && value > picture_place))
      return;
    const auto logo = part<neur::logo::Matrix>(matrix, 0);
    std::ranges::copy(logo, picture_matrix.begin());
    picture_place = value;
    return;
  }
  const uint32_t picture = picture_place;
  if (!(picture & 0xffff))
    return;
  const auto line = part<neur::logo::Matrix>(matrix, 0);
  const auto screen = part<std::array<int32_t, 2>>(part<void *>(object, object_view), view_size);
  const auto width = float(screen[0]), height = float(screen[1]);
  // Flat, and across the middle of the screen; the logo's opening has others.
  if (!(line[0] > 50 * std::abs(line[5])) ||
      !(std::abs(line[7] - line[5] / 2 - height / 2) < height / 200))
    return;
  neur::logo::Matrix logo;
  std::ranges::copy(picture_matrix, logo.begin());
  const auto moved = neur::logo::into_scene(line, logo, width, height);
  memcpy(matrix, &moved, sizeof(moved));
  value = (value & 0xff000000) | (picture - 1);
  memcpy(place, &value, sizeof(value));
}
static uint64_t WINAPI fill_hook(void *draw) {
  const auto result = original_fill(draw);
  if (any_coloured.load(std::memory_order_relaxed))
    keep_colours(draw);
  return result;
}

static uint64_t WINAPI place_hook(void *object, void *command, void *same, void *thing,
                                  void *view, void *eye) {
  const auto result = original_place(object, command, same, thing, view, eye);
  if (result && any_coloured.load(std::memory_order_relaxed))
    put_line_behind(object, command, thing);
  return result;
}

// Called by the bridge thread all the time, with whether the bridge is there.
static void follow(bool bridge) {
  std::lock_guard<std::recursive_mutex> lock(mutex);
  if (!installed_ms)
    return;
  if (!finished && !reported && now_ms() - installed_ms > 120000) {
    reported = true;
    const auto count = std::ranges::count_if(
        images, [](const auto &image) { return !image.pixels.empty(); });
    log_line("title logo left alone so far: found " + std::to_string(count) + " of its " +
             std::to_string(neur::logo::layer_count) + " textures");
  }
  if (connected == bridge)
    return;
  connected = bridge;
  show_all();
}

template <class Install> static void install(const Install &hook) {
  for (const auto &function : neur::code::title_logo)
    if (!code_matches(build->*function.site, function.bytes)) {
      log_line("title logo left alone: unexpected code at " + hex(build->*function.site));
      return;
    }
  const bool hooked =
      hook(exe_base + build->destroy_texture, reinterpret_cast<void *>(&destroy_hook),
           reinterpret_cast<void **>(&original_destroy)) &&
      hook(exe_base + build->fill_draw, reinterpret_cast<void *>(&fill_hook),
           reinterpret_cast<void **>(&original_fill)) &&
      hook(exe_base + build->place_draw, reinterpret_cast<void *>(&place_hook),
           reinterpret_cast<void **>(&original_place)) &&
      hook(exe_base + build->create_texture, reinterpret_cast<void *>(&create_hook),
           reinterpret_cast<void **>(&original_create));
  std::lock_guard<std::recursive_mutex> lock(mutex);
  if (hooked)
    installed_ms = now_ms();
  else
    log_line("title logo left alone: its functions could not be hooked");
}

} // namespace logo
