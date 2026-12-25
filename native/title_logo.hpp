#pragma once

#include <algorithm>
#include <array>
#include <cmath>
#include <cstdint>
#include <cstdlib>
#include <cstring>
#include <optional>
#include <span>
#include <utility>
#include <vector>

// The title screen's logo with "NeuR" for "NieR". The game draws it from a few
// textures that lie over each other; new ones are drawn here from the player's own.
// The letters come from the logo itself: the e moves up to the N, and the u is the one
// of "Automata". Nothing of the game's picture is stored here, only where to cut it.
namespace neur::logo {

struct Pixel {
  uint8_t r{}, g{}, b{}, a{};
  bool operator==(const Pixel &) const = default;
};
struct Image {
  int width{}, height{};
  std::vector<Pixel> pixels;
  Image() = default;
  Image(int w, int h) : width(w), height(h), pixels(size_t(w) * size_t(h)) {}
  Pixel &at(int x, int y) { return pixels[size_t(y) * size_t(width) + size_t(x)]; }
  const Pixel &at(int x, int y) const { return pixels[size_t(y) * size_t(width) + size_t(x)]; }
};

enum class Layer {
  letters, // the whole logo in white, without the gear
  shadow,  // the soft dark edge behind it
  picture, // the logo as it stays on screen: "Automata" runs into the white blocks
  gear,    // the turning gear on the i
  thin,    // the widely set thin letters that flash while the logo builds up
  count
};
inline constexpr size_t layer_count = static_cast<size_t>(Layer::count);
struct Texture {
  int width, height;
  uint64_t hash; // of the largest mip level as the game stores it (BC3)
};
inline constexpr std::array<Texture, layer_count> textures{{
    {2048, 512, 0x54f7d0b3d8aae2f8},
    {2048, 512, 0xdd59998a5a7a0045},
    {2048, 512, 0xf43a51645878dd29},
    {128, 128, 0x7eebea88d4d64d8b},
    {1024, 64, 0x1cdab75a72b2cc51},
}};

inline constexpr size_t dds_header = 128;
constexpr uint32_t dds_word(std::span<const uint8_t> dds, size_t at) {
  return uint32_t(dds[at]) | uint32_t(dds[at + 1]) << 8 | uint32_t(dds[at + 2]) << 16 |
         uint32_t(dds[at + 3]) << 24;
}
inline constexpr uint32_t dds_magic = 0x20534444, dds_dxt5 = 0x35545844;

// FNV-1a over 8 bytes at a time; the sizes are multiples of 16.
constexpr uint64_t content_hash(std::span<const uint8_t> bytes) {
  uint64_t hash = 0xcbf29ce484222325;
  for (size_t i = 0; i + 8 <= bytes.size(); i += 8)
    hash = (hash ^ (uint64_t(dds_word(bytes, i)) | uint64_t(dds_word(bytes, i + 4)) << 32)) *
           0x100000001b3;
  return hash;
}

constexpr bool has_header_of(std::span<const uint8_t> dds, const Texture &as) {
  return dds.size() >= dds_header && dds_word(dds, 0) == dds_magic &&
         dds_word(dds, 84) == dds_dxt5 && dds_word(dds, 16) == uint32_t(as.width) &&
         dds_word(dds, 12) == uint32_t(as.height);
}
// Whether the header alone lets a texture be one of the layers.
constexpr bool may_be_layer(std::span<const uint8_t> header) {
  return std::ranges::any_of(textures,
                             [&](const auto &as) { return has_header_of(header, as); });
}
// The largest mip level's bytes when the header is that of a layer's texture.
inline std::span<const uint8_t> layer_pixels(std::span<const uint8_t> dds, const Texture &as) {
  const size_t size = size_t(as.width) * size_t(as.height);
  if (!has_header_of(dds, as) || dds.size() < dds_header + size)
    return {};
  return dds.subspan(dds_header, size);
}
// Which layer a texture is. Another edition's logo or a mod's is none.
inline std::optional<Layer> identify(std::span<const uint8_t> dds) {
  std::optional<uint64_t> hash;
  Texture hashed{};
  for (size_t i = 0; i < layer_count; ++i) {
    const auto pixels = layer_pixels(dds, textures[i]);
    if (pixels.empty())
      continue;
    if (!hash || hashed.width != textures[i].width) {
      hash = content_hash(pixels);
      hashed = textures[i];
    }
    if (*hash == textures[i].hash)
      return static_cast<Layer>(i);
  }
  return std::nullopt;
}

// BC3 as Direct3D reads it: 16 bytes for 4x4 pixels, alpha and then colour.
inline void decode_block(const uint8_t *in, std::array<Pixel, 16> &out) {
  std::array<int, 8> alpha{in[0], in[1]};
  for (int i = 2; i < 8; ++i)
    alpha[size_t(i)] = in[0] > in[1] ? ((8 - i) * in[0] + (i - 1) * in[1] + 3) / 7
                       : i < 6       ? ((6 - i) * in[0] + (i - 1) * in[1] + 2) / 5
                       : i == 6      ? 0
                                     : 255;
  uint64_t alpha_bits{};
  for (int i = 0; i < 6; ++i)
    alpha_bits |= uint64_t(in[2 + i]) << (8 * i);
  std::array<std::array<int, 3>, 4> colour{};
  for (size_t i = 0; i < 2; ++i) {
    const int c = in[8 + 2 * i] | in[9 + 2 * i] << 8;
    const int r = c >> 11, g = c >> 5 & 63, b = c & 31;
    colour[i] = {r << 3 | r >> 2, g << 2 | g >> 4, b << 3 | b >> 2};
  }
  for (size_t i = 0; i < 3; ++i) {
    colour[2][i] = (2 * colour[0][i] + colour[1][i] + 1) / 3;
    colour[3][i] = (colour[0][i] + 2 * colour[1][i] + 1) / 3;
  }
  for (size_t i = 0; i < 16; ++i) {
    const auto &c = colour[in[12 + i / 4] >> (2 * (i % 4)) & 3];
    out[i] = {uint8_t(c[0]), uint8_t(c[1]), uint8_t(c[2]),
              uint8_t(alpha[alpha_bits >> (3 * i) & 7])};
  }
}
inline Image decode(std::span<const uint8_t> blocks, int width, int height) {
  Image image(width, height);
  std::array<Pixel, 16> block;
  for (int y = 0; y < height; y += 4)
    for (int x = 0; x < width; x += 4) {
      decode_block(&blocks[size_t(y / 4 * (width / 4) + x / 4) * 16], block);
      for (int i = 0; i < 16; ++i)
        image.at(x + i % 4, y + i / 4) = block[size_t(i)];
    }
  return image;
}

// A cut through the logo between two letters: x by row, straight between its points.
struct Point {
  int y, x;
};
using Cut = std::span<const Point>;
constexpr int cut_at(Cut cut, int y) {
  if (y <= cut.front().y)
    return cut.front().x;
  for (size_t i = 1; i < cut.size(); ++i)
    if (y < cut[i].y) {
      const auto &a = cut[i - 1], &b = cut[i];
      return a.x + (b.x - a.x) * (y - a.y) / (b.y - a.y);
    }
  return cut.back().x;
}
// The pixels from the left cut up to the right one, rows top to bottom, moved by dx.
struct Piece {
  Cut left, right;
  int top, bottom, dx;
};

// "NieR:Automata" in `letters`. All of it from the R on moves right and the N moves left
// by the same 42 pixels, so that the wider word stays in the middle of the screen.
inline constexpr int spread = 42;
// `picture` has the same letters one pixel further up and to the left.
inline constexpr int picture_offset = 1;
inline constexpr Point edge[] = {{0, 0}};
inline constexpr Point n_right[] = {{229, 312}, {230, 296}, {364, 296}, {365, 305}};
inline constexpr Point n_low_right[] = {{0, 270}};
// The tip of the N's right foot has grown together with the i's left one. The i's right
// foot has the same shape, 68 pixels further, and stands free.
inline constexpr int merged_from = 374, foot_distance = 68;
inline constexpr Point foot_left[] = {{0, 270 + foot_distance}};
inline constexpr Point foot_right[] = {{0, 378}};
inline constexpr Point e_left[] = {{344, 357}, {345, 364}, {364, 364}, {365, 379}};
inline constexpr Point e_right[] = {{364, 512}, {365, 499}};
inline constexpr Point u_left[] = {{230, 920}, {262, 930}, {300, 937}, {340, 943},
                                   {360, 949}, {370, 956}, {374, 962}, {378, 969}};
inline constexpr Point u_right[] = {{262, 1070}, {300, 1080}, {360, 1084}, {370, 1092}, {378, 1094}};
inline constexpr Piece new_word[] = {
    {edge, n_right, 0, merged_from, -spread},
    {edge, n_low_right, merged_from, 512, -spread},
    {foot_left, foot_right, merged_from, 512, -foot_distance - spread},
    {e_left, e_right, 225, 512, -109},
    {u_left, u_right, 225, 512, -542},
};
inline constexpr Point r_left[] = {{229, 490}, {230, 512}, {364, 512}, {365, 499}};

inline constexpr Point thin_n_right[] = {{0, 110}};
inline constexpr Point thin_e_left[] = {{0, 170}}, thin_e_right[] = {{0, 250}};
inline constexpr Point thin_u_left[] = {{0, 475}}, thin_u_right[] = {{0, 550}};
inline constexpr Point thin_r_left[] = {{0, 255}}, thin_end[] = {{0, 1024}};
inline constexpr Piece thin_word[] = {
    {edge, thin_n_right, 0, 64, 0},
    {thin_e_left, thin_e_right, 0, 64, -67},
    {thin_u_left, thin_u_right, 0, 64, -301},
    {thin_r_left, thin_end, 0, 64, 0},
};

// Lays a piece over the image; where two meet, the more opaque pixel stays.
inline void lay(Image &onto, const Image &from, const Piece &piece) {
  for (int y = piece.top; y < std::min(piece.bottom, from.height); ++y) {
    const int right = std::min(cut_at(piece.right, y), from.width);
    for (int x = std::max(cut_at(piece.left, y), 0); x < right; ++x) {
      const int to = x + piece.dx;
      if (to >= 0 && to < onto.width && from.at(x, y).a > onto.at(to, y).a)
        onto.at(to, y) = from.at(x, y);
    }
  }
}
inline Image compose(const Image &from, std::span<const Piece> pieces) {
  Image image(from.width, from.height);
  for (const auto &piece : pieces)
    lay(image, from, piece);
  return image;
}
inline constexpr Point letters_end[] = {{0, 2048}};
inline constexpr Piece rest{r_left, letters_end, 0, 512, spread};

// What to draw. The place of "Automata" and of the blocks is the same for every design.
struct Ellipse {
  int x{}, y{}, across{}, down{}; // the middle and the two radii
};
// An outline with one colour. `ink` is black in `picture` and a gap in `letters`.
inline constexpr Pixel ink{0, 0, 0, 0};
struct Shape {
  const char *path;
  Pixel colour;
};
// Paint on the white blocks of `picture`; what is dark stays dark.
struct Tint {
  int left, top, right, bottom;
  Pixel colour;
};
struct Design {
  std::span<const Piece> word; // the letters before the R, in `letters`
  std::span<const Piece> thin; // all of `thin`
  // The rest is in the coordinates of the new `picture`: a letter to take away, where the
  // white blocks behind it begin, as {x from, y}, the blocks to colour, and what to draw
  // over it all.
  Ellipse gone{};
  std::span<const Point> block_tops{};
  std::span<const Tint> tints{};
  std::span<const Shape> shapes{};
};
// As if the game had shipped with it.
inline constexpr Design stock{new_word, thin_word};

// The game lays the line under the logo over the finished scene, on a flat screen whose y runs
// down; the logo stands in the scene, facing the camera. Both are quads, from -1 to 0 in x and
// from 0 down to -1 in y, with a matrix of three rows. `logo_quad` is the logo's on that flat
// screen, at a height of 900: its size, and its top right corner from the middle.
using Matrix = std::array<float, 12>;
struct Quad {
  float width, height, right, top;
};
inline constexpr Quad logo_quad{961.9f, 243.2f, 479.0f, -180.1f};
inline constexpr float flat_height = 900;
// Where the line looks the same as a part of the scene, in the logo's plane.
inline Matrix into_scene(const Matrix &line, const Matrix &logo, float width, float height) {
  const float scale = height / flat_height;
  const float across = line[0] / (logo_quad.width * scale),
              down = -line[5] / (logo_quad.height * scale),
              x = ((line[3] - width / 2) / scale - logo_quad.right) / logo_quad.width,
              y = (logo_quad.top - (line[7] - height / 2) / scale) / logo_quad.height;
  Matrix moved = logo;
  for (size_t row = 0; row < moved.size(); row += 4) {
    moved[row] = logo[row] * across;
    moved[row + 1] = logo[row + 1] * down;
    moved[row + 3] = logo[row + 3] + logo[row] * x + logo[row + 1] * y;
  }
  return moved;
}

// The part of each pixel in one row that lies inside the outline, from 8 lines through it.
inline void add_coverage(std::span<const std::array<float, 4>> edges, int y,
                         std::vector<float> &row) {
  constexpr int lines = 8;
  std::fill(row.begin(), row.end(), 0.f);
  std::vector<float> at;
  for (int line = 0; line < lines; ++line) {
    const float height = float(y) + (float(line) + 0.5f) / lines;
    at.clear();
    for (const auto &[x0, y0, x1, y1] : edges)
      if ((y0 <= height) != (y1 <= height))
        at.push_back(x0 + (x1 - x0) * (height - y0) / (y1 - y0));
    std::ranges::sort(at);
    for (size_t i = 0; i + 1 < at.size(); i += 2)
      for (int x = std::max(int(at[i]), 0); x < int(row.size()) && float(x) < at[i + 1]; ++x)
        row[size_t(x)] +=
            (std::min(at[i + 1], float(x + 1)) - std::max(at[i], float(x))) / lines;
  }
}
// The straight pieces of an SVG path, moved by `offset` both ways.
inline std::vector<std::array<float, 4>> edges_of(const char *path, float offset) {
  std::vector<std::array<float, 4>> edges;
  std::array<float, 2> now{}, start{};
  const auto to = [&](std::array<float, 2> next) {
    edges.push_back({now[0], now[1], next[0], next[1]});
    now = next;
  };
  const auto point = [&] {
    std::array<float, 2> p{};
    for (auto &value : p) {
      char *end{};
      value = std::strtof(path, &end) + offset;
      path = end;
    }
    return p;
  };
  while (const char command = *path++) {
    if (command == 'M')
      now = start = point();
    else if (command == 'L')
      to(point());
    else if (command == 'C') {
      const auto a = now, b = point(), c = point(), d = point();
      constexpr int steps = 12;
      for (int i = 1; i <= steps; ++i) {
        const float t = float(i) / steps, u = 1 - t;
        std::array<float, 2> p{};
        for (size_t k = 0; k < 2; ++k)
          p[k] = u * u * u * a[k] + 3 * u * u * t * b[k] + 3 * u * t * t * c[k] + t * t * t * d[k];
        to(p);
      }
    } else if (command == 'Z')
      to(start);
  }
  return edges;
}
inline constexpr int baseline = 378; // the first row below the letters and the blocks
inline void draw_shapes(Image &image, const Design &design, Layer layer, int offset) {
  const bool picture = layer == Layer::picture;
  const auto &gone = design.gone;
  for (int y = -gone.down; y <= gone.down; ++y)
    for (int x = -gone.across; x <= gone.across; ++x) {
      if (x * x * gone.down * gone.down + y * y * gone.across * gone.across >=
          gone.across * gone.across * gone.down * gone.down)
        continue;
      int top = image.height;
      for (const auto &step : design.block_tops)
        if (gone.x + x >= step.y)
          top = step.x;
      image.at(gone.x + x + offset, gone.y + y + offset) =
          picture && gone.y + y >= top && gone.y + y < baseline ? Pixel{255, 255, 255, 255} : Pixel{};
    }
  std::vector<float> row(size_t(image.width));
  for (const auto &shape : design.shapes) {
    const auto edges = edges_of(shape.path, float(offset));
    const bool gap = shape.colour == ink && !picture;
    const Pixel colour{shape.colour.r, shape.colour.g, shape.colour.b, 255};
    for (int y = 0; y < image.height; ++y) {
      add_coverage(edges, y, row);
      for (int x = 0; x < image.width; ++x) {
        const float part = std::min(row[size_t(x)], 1.f);
        if (part <= 0)
          continue;
        auto &pixel = image.at(x, y);
        const float below = float(pixel.a) / 255 * (1 - part), whole = gap ? below : below + part;
        const auto mix = [&](uint8_t under, uint8_t over) {
          return gap || whole <= 0
                     ? under
                     : uint8_t(std::lround((float(under) * below + float(over) * part) / whole));
        };
        pixel = {mix(pixel.r, colour.r), mix(pixel.g, colour.g), mix(pixel.b, colour.b),
                 uint8_t(std::lround(whole * 255))};
      }
    }
  }
}

inline Image new_letters(const Image &letters, const Design &design) {
  auto image = compose(letters, design.word);
  lay(image, letters, rest);
  draw_shapes(image, design, Layer::letters, picture_offset);
  return image;
}
inline Image new_picture(const Image &letters, const Image &picture, const Design &design) {
  Image image(picture.width, picture.height);
  // From the R on, the picture's own pixels, transparent ones too.
  for (int y = 0; y < image.height; ++y)
    for (int x = cut_at(r_left, y + picture_offset) - picture_offset; x + spread < image.width; ++x)
      image.at(x + spread, y) = picture.at(x, y);
  const auto word = compose(letters, design.word);
  for (int y = 0; y + picture_offset < image.height; ++y)
    for (int x = 0; x + picture_offset < image.width; ++x)
      if (const auto &pixel = word.at(x + picture_offset, y + picture_offset);
          pixel.a > image.at(x, y).a)
        image.at(x, y) = pixel;
  for (const auto &tint : design.tints)
    for (int y = tint.top; y < tint.bottom; ++y)
      for (int x = tint.left; x < tint.right; ++x) {
        auto &pixel = image.at(x, y);
        const auto paint = [](uint8_t under, uint8_t over) {
          return uint8_t((under * over + 127) / 255);
        };
        pixel = {paint(pixel.r, tint.colour.r), paint(pixel.g, tint.colour.g),
                 paint(pixel.b, tint.colour.b), pixel.a};
      }
  draw_shapes(image, design, Layer::picture, 0);
  return image;
}

// The shadow is the letters made thicker and then blurred. A quarter of the size is
// enough for something this soft.
inline constexpr int shadow_scale = 4;
inline constexpr float shadow_spread = 6, shadow_blur = 4, shadow_opacity = 138;
struct Field {
  int width{}, height{};
  std::vector<float> values;
  Field(int w, int h) : width(w), height(h), values(size_t(w) * size_t(h)) {}
  float &at(int x, int y) { return values[size_t(y) * size_t(width) + size_t(x)]; }
  // The nearest one inside, for places outside.
  float nearest(int x, int y) const {
    return values[size_t(std::clamp(y, 0, height - 1)) * size_t(width) +
                  size_t(std::clamp(x, 0, width - 1))];
  }
};
inline Field shadow_of(const Image &letters) {
  Field small(letters.width / shadow_scale, letters.height / shadow_scale);
  for (int y = 0; y < letters.height; ++y)
    for (int x = 0; x < letters.width; ++x)
      small.at(x / shadow_scale, y / shadow_scale) +=
          float(letters.at(x, y).a) / (255.f * shadow_scale * shadow_scale);
  const auto inside = [&](int x, int y) {
    return x < 0 || y < 0 || x >= small.width || y >= small.height ? 0.f : small.at(x, y);
  };
  Field thick(small.width, small.height), across = thick, blurred = thick;
  constexpr int reach = int(shadow_spread) + 1;
  for (int dy = -reach; dy <= reach; ++dy)
    for (int dx = -reach; dx <= reach; ++dx) {
      const float part =
          std::clamp(shadow_spread + 0.5f - std::hypot(float(dx), float(dy)), 0.f, 1.f);
      if (part <= 0)
        continue;
      for (int y = 0; y < small.height; ++y)
        for (int x = 0; x < small.width; ++x)
          thick.at(x, y) = std::max(thick.at(x, y), part * inside(x + dx, y + dy));
    }
  constexpr int radius = int(3 * shadow_blur);
  std::array<float, 2 * radius + 1> weights{};
  float sum{};
  for (int i = -radius; i <= radius; ++i)
    sum += weights[size_t(i + radius)] =
        std::exp(-float(i * i) / (2 * shadow_blur * shadow_blur));
  const auto blur = [&](Field &out, const Field &in, int dx, int dy) {
    for (int y = 0; y < in.height; ++y)
      for (int x = 0; x < in.width; ++x)
        for (int i = -radius; i <= radius; ++i)
          if (const int fx = x + i * dx, fy = y + i * dy;
              fx >= 0 && fy >= 0 && fx < in.width && fy < in.height)
            out.at(x, y) += weights[size_t(i + radius)] / sum * in.nearest(fx, fy);
  };
  blur(across, thick, 1, 0);
  blur(blurred, across, 0, 1);
  return blurred;
}
inline constexpr int shadow_blend_from = 620, shadow_blend_to = 740;
// From the R on this is the game's own shadow, moved with the letters.
inline Image new_shadow(const Image &drawn_letters, const Image &shadow) {
  const auto soft = shadow_of(drawn_letters);
  Image image(shadow.width, shadow.height);
  for (int y = 0; y < image.height; ++y)
    for (int x = 0; x < image.width; ++x) {
      const float own = float(shadow.at(std::max(x - spread, 0), y).a);
      const float u = (float(x) + 0.5f) / shadow_scale - 0.5f,
                  v = (float(y) + 0.5f) / shadow_scale - 0.5f;
      const int left = int(std::floor(u)), top = int(std::floor(v));
      const float fu = u - float(left), fv = v - float(top);
      const float drawn =
          shadow_opacity *
          ((soft.nearest(left, top) * (1 - fu) + soft.nearest(left + 1, top) * fu) * (1 - fv) +
           (soft.nearest(left, top + 1) * (1 - fu) + soft.nearest(left + 1, top + 1) * fu) * fv);
      const float t = std::clamp(float(x - shadow_blend_from) /
                                     float(shadow_blend_to - shadow_blend_from),
                                 0.f, 1.f);
      image.at(x, y).a = uint8_t(std::lround(drawn + (own - drawn) * t));
    }
  return image;
}

using Layers = std::array<Image, layer_count>;
inline Layers redraw(const Layers &own, const Design &design) {
  const auto &at = [&](Layer layer) -> const Image & { return own[size_t(layer)]; };
  const auto &letters = at(Layer::letters);
  auto drawn = new_letters(letters, design);
  auto shadow = new_shadow(drawn, at(Layer::shadow));
  return {std::move(drawn), std::move(shadow), new_picture(letters, at(Layer::picture), design),
          Image(at(Layer::gear).width, at(Layer::gear).height), // no i, no gear
          compose(at(Layer::thin), design.thin)};
}

// Half the size. Transparent pixels do not count for the colour.
inline Image halve(const Image &image) {
  Image small(std::max(image.width / 2, 1), std::max(image.height / 2, 1));
  for (int y = 0; y < small.height; ++y)
    for (int x = 0; x < small.width; ++x) {
      std::array<int, 4> sum{}, plain{};
      for (int i = 0; i < 4; ++i) {
        const auto &p = image.at(std::min(2 * x + i % 2, image.width - 1),
                                 std::min(2 * y + i / 2, image.height - 1));
        const std::array<int, 3> rgb{p.r, p.g, p.b};
        for (size_t c = 0; c < 3; ++c) {
          sum[c] += rgb[c] * p.a;
          plain[c] += rgb[c];
        }
        sum[3] += p.a;
      }
      const auto colour = [&](size_t c) {
        return uint8_t(sum[3] ? (sum[c] + sum[3] / 2) / sum[3] : (plain[c] + 2) / 4);
      };
      small.at(x, y) = {colour(0), colour(1), colour(2), uint8_t((sum[3] + 2) / 4)};
    }
  return small;
}
// An uncompressed DDS file with all its mip levels.
inline std::vector<uint8_t> encode_dds(Image image) {
  std::vector<uint8_t> dds(dds_header);
  const auto put = [&](size_t at, uint32_t value) {
    for (size_t i = 0; i < 4; ++i)
      dds[at + i] = uint8_t(value >> (8 * i));
  };
  put(0, dds_magic);
  put(4, 124);     // header size
  put(8, 0x2100f); // caps, height, width, pitch, pixel format, mip count
  put(12, uint32_t(image.height));
  put(16, uint32_t(image.width));
  put(20, uint32_t(image.width) * 4);
  put(76, 32);   // pixel format size
  put(80, 0x41); // RGB with alpha
  put(88, 32);   // bits
  put(92, 0xff);
  put(96, 0xff00);
  put(100, 0xff0000);
  put(104, 0xff000000);
  put(108, 0x401008); // complex, texture, mip maps
  for (uint32_t level = 1;; ++level) {
    const auto at = dds.size();
    dds.resize(at + image.pixels.size() * sizeof(Pixel));
    static_assert(sizeof(Pixel) == 4);
    std::memcpy(&dds[at], image.pixels.data(), dds.size() - at);
    if (image.width == 1 && image.height == 1) {
      put(28, level);
      return dds;
    }
    image = halve(image);
  }
}

} // namespace neur::logo
