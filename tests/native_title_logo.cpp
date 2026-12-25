#include "title_logo_neuro.hpp"

#include <cassert>

using namespace neur::logo;

// Everything here is made up: a letter is a block of one colour where the logo has one.
static constexpr Pixel white{255, 255, 255, 255};
static void fill(Image &image, int left, int top, int right, int bottom, Pixel with = white) {
  for (int y = top; y < bottom; ++y)
    for (int x = left; x < right; ++x)
      image.at(x, y) = with;
}
static std::vector<uint8_t> dds_of(const Texture &as) {
  std::vector<uint8_t> dds(dds_header + size_t(as.width) * size_t(as.height));
  const auto put = [&](size_t at, uint32_t value) { std::memcpy(&dds[at], &value, 4); };
  put(0, dds_magic);
  put(12, uint32_t(as.height));
  put(16, uint32_t(as.width));
  put(84, dds_dxt5);
  return dds;
}

static void only_the_games_own_logo_is_taken() {
  const auto &as = textures[size_t(Layer::gear)];
  auto dds = dds_of(as);
  assert(may_be_layer(dds) && layer_pixels(dds, as).size() == 128 * 128);
  assert(!identify(dds)); // the right size, another picture
  dds.pop_back();
  assert(may_be_layer(dds) && layer_pixels(dds, as).empty() && !identify(dds));
  dds[16] = 64; // another width
  assert(!may_be_layer(dds));
  auto other_format = dds_of(as);
  other_format[84] = 0;
  assert(!may_be_layer(other_format));
  assert(!may_be_layer(std::span(dds).first(100)) && !identify({}));

  std::vector<uint8_t> bytes(16);
  const auto zeros = content_hash(bytes);
  bytes[15] = 1;
  assert(content_hash(bytes) != zeros);
}

static void blocks_are_read_as_direct3d_reads_them() {
  std::array<Pixel, 16> out;
  // Alpha 255 to 0 in eight steps; red and blue with two mixes between them.
  decode_block(std::array<uint8_t, 16>{255, 0, 0b10'001'000, 0b000'0'011'0, 0, 0, 0, 0, //
                                       0x00, 0xf8, 0x1f, 0x00, 0b11'10'01'00, 0, 0, 0}
                   .data(),
               out);
  assert((out[0] == Pixel{255, 0, 0, 255}));
  assert((out[1] == Pixel{0, 0, 255, 0}));
  assert((out[2] == Pixel{170, 0, 85, 219}));
  assert((out[3].r == 85 && out[3].b == 170));
  // The other alpha order has 0 and 255 as its last two values.
  decode_block(std::array<uint8_t, 16>{10, 20, 0b00'111'110, 0, 0, 0, 0, 0}.data(), out);
  assert(out[0].a == 0 && out[1].a == 255 && out[2].a == 10);
}

static void a_cut_is_straight_between_its_points() {
  constexpr Point cut[] = {{10, 100}, {20, 120}, {21, 50}};
  static_assert(cut_at(cut, 0) == 100 && cut_at(cut, 15) == 110 && cut_at(cut, 20) == 120 &&
                cut_at(cut, 21) == 50 && cut_at(cut, 400) == 50);
}

static void a_piece_moves_and_never_covers_what_is_there() {
  constexpr Point left[] = {{0, 2}}, right[] = {{0, 6}};
  Image from(8, 4), onto(8, 4);
  fill(from, 0, 0, 8, 4, {9, 9, 9, 100});
  onto.at(1, 1) = white;
  onto.at(2, 1) = {1, 1, 1, 50};
  lay(onto, from, {left, right, 1, 3, -3}); // 2 to 5 lands on -1 to 2
  assert(onto.at(0, 1).a == 100 && onto.at(1, 1) == white && onto.at(2, 1).a == 100);
  assert(onto.at(3, 1).a == 0 && onto.at(0, 0).a == 0 && onto.at(0, 3).a == 0);
}

static Layers made_up() {
  Layers own;
  for (size_t i = 0; i < layer_count; ++i)
    own[i] = Image(textures[i].width, textures[i].height);
  auto &letters = own[size_t(Layer::letters)], &picture = own[size_t(Layer::picture)];
  constexpr Pixel n{1, 1, 1, 255}, i{2, 2, 2, 255}, e{3, 3, 3, 255}, r{4, 4, 4, 255},
      u{5, 5, 5, 255}, dark{6, 6, 6, 255};
  fill(letters, 240, 220, 290, 373, n);
  fill(letters, 310, 240, 350, 373, i);
  fill(letters, 385, 240, 490, 373, e);
  fill(letters, 520, 220, 700, 373, r);
  fill(letters, 965, 240, 1065, 340, u);
  fill(letters, 1200, 240, 1800, 373, r);
  picture = Image(letters.width, letters.height);
  for (int y = 1; y < picture.height; ++y)
    for (int x = 1; x < 1100; ++x)
      picture.at(x - 1, y - 1) = letters.at(x, y);
  fill(picture, 1200, 200, 1800, 373, dark);
  fill(own[size_t(Layer::gear)], 0, 0, 128, 128);
  fill(own[size_t(Layer::shadow)], 1500, 100, 1600, 200, {0, 0, 0, 90});
  return own;
}
static bool has(const Image &image, uint8_t red) {
  return std::ranges::any_of(image.pixels, [&](Pixel p) { return p.a && p.r == red; });
}
static void the_stock_design_spells_neu_and_keeps_the_rest() {
  const auto own = made_up();
  const auto drawn = redraw(own, stock);
  for (const auto layer : {Layer::letters, Layer::picture}) {
    const auto &before = own[size_t(layer)], &after = drawn[size_t(layer)];
    assert(after.width == before.width && after.height == before.height);
    const int off = layer == Layer::picture ? picture_offset : 0;
    // N, e, u and R from left to right, with no i among them.
    assert(after.at(220 - off, 300).r == 1 && after.at(330 - off, 300).r == 3 &&
           after.at(470 - off, 300).r == 5 && after.at(600 - off, 300).r == 4);
    assert(!has(after, 2));
    // From the R on, the game's own picture, moved.
    for (int y = 0; y < after.height; y += 7)
      for (int x = 720; x + spread < after.width; ++x)
        assert(after.at(x + spread, y) == before.at(x, y));
  }
  assert(std::ranges::none_of(drawn[size_t(Layer::gear)].pixels, [](Pixel p) { return p.a; }));
  const auto &shadow = drawn[size_t(Layer::shadow)];
  assert(shadow.at(1550 + spread, 150).a == 90);         // the game's own
  assert(shadow.at(330, 300).a > 60 && !shadow.at(330, 40).a); // drawn behind the e
}

static void the_neuro_design_has_a_gear_for_the_o() {
  auto own = made_up();
  fill(own[size_t(Layer::picture)], 1200, 195, 1800, 200, white);
  const auto drawn = redraw(own, neuro);
  const auto &letters = drawn[size_t(Layer::letters)], &picture = drawn[size_t(Layer::picture)];
  const auto both = [&](int x, int y, Pixel in_picture, Pixel in_letters) {
    assert(picture.at(x, y) == in_picture);
    assert(letters.at(x + picture_offset, y + picture_offset) == in_letters);
  };
  both(1225, 310, pink, pink);
  both(1345, 350, light_blue, light_blue);
  assert((picture.at(1283, 310) == Pixel{0, 0, 0, 255}) && letters.at(1284, 311).a == 0); // heart
  assert(picture.at(1232, 355) == white);     // the block shows where the o was
  assert(picture.at(1213, 290).a == 0);       // and nothing beside it
  // Coloured blocks: the white of one takes the colour, the dark and the clear stay.
  assert(picture.at(1470, 197) == light_blue && picture.at(1510, 206).b == 6 * pink.b / 255);
  assert(picture.at(1470, 190).a == 0 && picture.at(1420, 197) == white);
  assert(redraw(own, stock)[size_t(Layer::picture)].at(1225, 310) != pink);
}

static uint32_t word(const std::vector<uint8_t> &dds, size_t at) { return dds_word(dds, at); }
// The quad's corner at `right` and `down`, each 0 or 1 of its size, where the matrix puts it.
static std::array<float, 3> corner(const Matrix &at, float right, float down) {
  std::array<float, 3> result{};
  for (size_t i = 0; i < 3; ++i)
    result[i] = at[4 * i] * (right - 1) - at[4 * i + 1] * down + at[4 * i + 3];
  return result;
}
static void the_line_lands_on_the_logo_where_it_lay_on_the_screen() {
  const Matrix logo{.9f, .1f, .4f, .7f, 0, .2f, -.1f, 7.7f, -.4f, 0, .9f, 2.1f};
  // Half as wide as the logo and a tenth as high, from its middle to its right, at its foot.
  for (const float scale : {1.f, 1.6f}) {
    const Matrix line{logo_quad.width / 2 * scale, 0, 0, (800 + logo_quad.right) * scale,
                      0, -logo_quad.height / 10 * scale, 0,
                      (450 + logo_quad.top + logo_quad.height * .9f) * scale, 0, 0, 1, 0};
    const auto moved = into_scene(line, logo, 1600 * scale, 900 * scale);
    for (const float right : {0.f, 1.f})
      for (const float down : {0.f, 1.f}) {
        const auto is = corner(moved, right, down),
                   wanted = corner(logo, (1 + right) / 2, .9f + down / 10);
        for (size_t i = 0; i < 3; ++i)
          assert(std::abs(is[i] - wanted[i]) < .001f);
      }
  }
}

static void a_new_texture_has_every_mip_level() {
  Image image(8, 2);
  fill(image, 0, 0, 1, 2, {200, 100, 50, 255});
  const auto dds = encode_dds(image);
  assert(word(dds, 0) == dds_magic && word(dds, 12) == 2 && word(dds, 16) == 8);
  assert(word(dds, 28) == 4 && dds.size() == dds_header + 4 * (16 + 4 + 2 + 1));
  assert(dds[dds_header] == 200 && dds[dds_header + 2] == 50);
  // Half of the pixel is clear, and that does not darken its colour.
  const auto *half = &dds[dds_header + 4 * 16];
  assert(half[0] == 200 && half[1] == 100 && half[2] == 50 && half[3] == 128);
}

int main() {
  only_the_games_own_logo_is_taken();
  blocks_are_read_as_direct3d_reads_them();
  a_cut_is_straight_between_its_points();
  a_piece_moves_and_never_covers_what_is_there();
  the_stock_design_spells_neu_and_keeps_the_rest();
  the_neuro_design_has_a_gear_for_the_o();
  the_line_lands_on_the_logo_where_it_lay_on_the_screen();
  a_new_texture_has_every_mip_level();
}
