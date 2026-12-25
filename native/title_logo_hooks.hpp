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

using Create = uint64_t(WINAPI *)(void *device, void *texture, const Source *);
using Destroy = void *(WINAPI *)(void *views);
static Create original_create{};
static Destroy original_destroy{};

// IUnknown. Its header also declares the DLL functions that dinput8.cpp exports.
struct View {
  virtual HRESULT WINAPI QueryInterface(const GUID &, void **) = 0;
  virtual ULONG WINAPI AddRef() = 0;
  virtual ULONG WINAPI Release() = 0;
};

struct Loaded {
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

static void **view_slot(void *views) { return static_cast<void **>(views) + 1; }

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
  loaded.push_back({views, *layer, own});
  if (!finished) {
    const auto &as = neur::logo::textures[size_t(*layer)];
    images[size_t(*layer)] =
        neur::logo::decode(neur::logo::layer_pixels(dds, as), as.width, as.height);
    if (std::ranges::none_of(images, [](const auto &image) { return image.pixels.empty(); }))
      draw(device, source);
  }
  std::ranges::for_each(loaded, show);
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
  }
  return original_destroy(views);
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
  std::ranges::for_each(loaded, show);
}

template <class Install> static void install(const Install &hook) {
  for (const auto &function : neur::code::texture_functions)
    if (!code_matches(build->*function.site, function.bytes)) {
      log_line("title logo left alone: unexpected code at " + hex(build->*function.site));
      return;
    }
  const bool hooked =
      hook(exe_base + build->destroy_texture, reinterpret_cast<void *>(&destroy_hook),
           reinterpret_cast<void **>(&original_destroy)) &&
      hook(exe_base + build->create_texture, reinterpret_cast<void *>(&create_hook),
           reinterpret_cast<void **>(&original_create));
  std::lock_guard<std::recursive_mutex> lock(mutex);
  if (hooked)
    installed_ms = now_ms();
  else
    log_line("title logo left alone: its functions could not be hooked");
}

} // namespace logo
