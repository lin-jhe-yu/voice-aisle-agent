# Extraction quality: price, age, brand, piece count, ASIN, features
Issue: [A5]   Owner: Teammate1   Date: 2026-11-17   Status: final (updated 2026-11-19 after review; updated 2026-11-20 after the second review and the teammate check)

## Question

How well do the extractors in `src/voice_aisle_agent/data/extractors.py` work on the real data, and where are they unreliable?

## Method

Ran the build on the 3,765-product slice and read samples against the raw text. Claude wrote the first samples. On 2026-11-20 Diana (dianachen1013) re-checked the price, ASIN, and coverage tables against the data, read the whole curated brand list (77 words), and read 70 fresh random samples (seed 11: 20 ages, 20 products with a brand, 10 without, 20 piece counts); the results are under "Teammate check" below. Nobody compared any value with the live product pages.

## Result

| Extractor | Coverage | Notes |
|---|---|---|
| Price | 99.5% (3,745 rows) | The text must start with a dollar sign; 20 rows have no price |
| Minimum age (from the specification) | 78.3% | Months are converted to years; the lower end of a range is used |
| Piece count (title only) | 13.2% (497 rows) | About Product counts were dropped, see below |
| ASIN (from the product URL) | 100% | The `Asin` column itself is empty |
| Features (About Product, boilerplate removed) | 96.5% | The fixed Amazon sentence is gone |
| Brand | 54.2%, 149 distinct brands | Everything else stays null (unknown) |
| `rating`, `ingredients` | always null | Not in the data |

### Price

| Form of the text in the data | Rows | Result |
|---|---|---|
| plain amount (`$12.99`) | 3,702 | parsed |
| the amount twice (`$24.99 $24.99`, `$9.99 $ 9 . 99`) | 42 | the first amount |
| a range (`$4.47 - $24.47`) | 1 | the lower amount |
| "Total price:" | 9 | missing |
| empty | 4 | missing |
| "from N sellers" | 3 | missing |
| "Currently unavailable." | 2 | missing |
| shipping text (mentions `$25.00` and `$5.99`) | 2 | missing |

Spaces inside an amount (`$ 9 . 99`) are ignored, so a row whose text starts with that form gets its cents; in this slice the spaced form only appears as the second copy, so no price changed (found by the second review). Found by the first review: the first version took the first number anywhere, so "from 4 sellers" gave $4, "from 8 sellers" gave $8, and the shipping text gave $5. These 4 rows are now missing. For a price range the build keeps the lower amount, so such a product looks cheaper than its dearest variant.

### Minimum age: sample of 20

20 random specification fragments, each compared with the parsed value: all 20 read as expected (`36months-10years` gives 3, `10month-3years` gives 0.83, `5-15years` gives 5, `0-8years` gives 0, `14yearsandup` gives 14). That only shows the parser reads the text correctly, not that the text is true for the product.

817 products have both a specification age and an age in the title or About Product.

| Measure | Value |
|---|---|
| The two ages agree within 9 months | 78.5% |
| Specification age at least 2 years lower than the text age | 88 products (10.8%) |
| Specification age at least 2 years higher than the text age | 30 products |
| Products whose specification age is under 1 year | 317 (8.4% of the slice) |
| ...of those, the text says 3 years or more | 41 |
| Rows with a text age and no specification age | 124 |

The text parser reads the unit after a range or a plus sign, so "Ages 6-18 months" is 0.5 years and "Ages 18 months+" is 1.5 (found by the second review: it used to return 6 and miss the months forms). That fix found a text age for 102 more products, and the numbers above are after it.

The specification gives the manufacturer's range for the whole listing, so its lower end can be far too low (a game listed as "6 months and up"). The text age is therefore **not** used to fill `min_age_years`. It is available as `min_age_years_from_text` for the age guardrail (B7) as a second opinion; a conservative rule is to use the higher of the two ages when both exist.

### ASIN

The URL gives an ASIN for all 3,765 rows. The specification also names an ASIN on 3,445 rows, and it equals the URL's on 3,443 of them. The 2 that differ are listings with variants (a Crayola crayon pack and a VTech piano); the URL's ASIN is the one used.

### Brand

Rules (see `config/slice.yaml` and `learn_brand_prefixes`): a single first word is a brand only if it is in a curated list of 77 words, and a listed word is never extended, so product lines ("LEGO City") never replace "LEGO". Any other brand is a two-word phrase that starts at least 5 titles, unless its first word is a number or in `skip_first_words` (articles and generic words such as Wooden, Magnetic, Plush); it is not extended by the next title word. A phrase ending in "&" or "and" becomes the three-word name under it ("Melissa & Doug"). Twelve names that need more words are listed in `multi_word_brands` (My Little Pony, Late for the Sky, Fantasy Flight Games, White Mountain Puzzles, Mega Construx, and others). Counting ignores capitalization and edge punctuation.

Found by the first review: the first version also accepted bare first words that start titles of several makers (My, School, Green, First, Creative, Power, Tiny, Late, Steve, Just, about 105 rows) and counted ALEX and Alex separately. Found by the second review, on small synthetic inputs: a listed word could disappear when most of its titles shared a product line, generic phrases ("1000 Piece", "Wooden Puzzle") could become brands, product words were added to a complete brand ("Green Toys Dump"), and a phrase ending in "&" could be kept ("Melissa &"). All four are fixed and covered by unit tests. On the real slice the fix changed 19 brands, all three-word names shortened or completed: TAMASHII NATIONS Bandai to TAMASHII NATIONS (7), Original 3D Crystal to Original 3D (5), Artool Freehand Airbrush to Artool Freehand (5), and Little Live to Little Live Pets (2).

20 random products with a brand: 17 are the maker (for example Steiff, McFarlane Toys, Fisher-Price, Wild Republic, Mary Meyer, Manhattan Toy, Bicycle, Aurora), 3 are a licence or product line rather than the maker (My Little Pony, Avengers, Disney), and none is wrong. Some entries in the curated list are licences on purpose (Disney, DC, Marvel, WWE, Pokemon, Transformers, Enchantimals) because the title leads with them.

10 random products without a brand: 6 are real brands that start fewer than 5 titles or are not in the curated list (Think Fun, Ivy Lane Design, Faber-Castell, Hauck, WordSpiel, me & my BIG ideas) and 4 are not brand-led titles. The rules prefer an unknown brand to a wrong one.

### Teammate check (2026-11-20)

- **Tables.** The price-form counts (3,702 plain, 42 twice, 1 range, 20 missing) and the ASIN agreement (3,443 of 3,445) reproduce exactly.
- **Curated brand list, all 77 words.** 61 are the maker. 10 are a licence or product line that titles lead with (Avengers, Barbie, DC, Disney, Enchantimals, Marvel, Pokemon, Transformers, WWE, and Playskool, a Hasbro brand); kept on purpose, as noted in the config. "Mega" covered two lines, so Mega Construx (18 products) and Mega Bloks (6) were added to `multi_word_brands`; 3 other "Mega" titles keep "Mega". "JC" is no longer used (all its titles are JC Toys). "Posterazzi" is the right maker, but its 9 items are photo prints, 8 of them filed under Toy Figures: not toys. Three titles that start "Disney/Pixar" or "Disney's" get no brand, because the first word is not exactly "Disney".
- **20 specification ages.** All 20 are parsed as written. One source text reads "10-1years" (a chess set), likely a typo; the parser keeps 10. One item is an adult RPG sourcebook, a book rather than a toy.
- **20 products with a brand.** All 20 brands are right (after the Mega split). One is a Posterazzi photo print.
- **10 products without a brand.** 7 have no brand at the start of the title (a licence, a game name, a person's name), 2 are real brands the rules miss because they start fewer than 5 titles (Avanti, Mrs. Grossman's), and 1 is unclear ("Delta").
- **Brand in the 150-title manual check** (slice-quality note): 81 of 150 titles have a brand, and none of them is a wrong maker. 39 titles with no brand name a clear maker the rules missed, for example Klutz, Perler, Mega Bloks, Plus-Plus, Schleich, Estes, Scalextric, Maisto, Steve Jackson Games, and AmazonBasics. They were counted by reading each title: 37 start with the maker, and 2 name it later (#21 "Thomas & Friends Fisher-Price ..." and #43 "... AND Mega Bloks ..."). Another 12 brands are a licence, not the maker (Avengers, DC, Disney, Star Wars, Transformers, WWE, My Little Pony). The team keeps licences in the column and labels it "brand or licence" in the comparison table (decided in the review of #68). The numbers are the same under the rules after the second review.
- **20 title piece counts.** All 20 are plausible; 5 have a price per piece that rounds to $0.01, which is what #60 proposes to fix.

The row-by-row review sheet is kept by Diana and can be shared on request (see PR #61).

### Piece count

Counts taken from About Product were wrong too often: in a sample of 25, 6 were cross-sold products ("add the 48-piece puzzle"), component counts ("12-piece puzzle" inside a set of 5 puzzles, "18 pieces of track"), or marketing text ("300, 550, or 1,500 piece puzzles"). They are no longer used; only the title counts (13.2%). 20 random title-based counts all read as plausible (puzzles, LEGO sets, sticker packs), but none was checked against the product page. Found later, in the review of #96 (2026-11-26): a title can name the size of what an accessory holds, not its own pieces. "LAVIEVERT Jigsaw Puzzle Roll Mat ... Jigroll Up to 1,500 Pieces" (`4dcdafe388ad25259733d79ddb2485f7`) is a storage mat with `piece_count` 1500. It is listed at 12+, so the piece-count safety rule changes nothing for it.

### Missing values in the saved table

A parquet file read with pandas returns missing values as NaN (floats) or `<NA>` (integers), not as null. Code that returns products, such as `rag.search`, must use `voice_aisle_agent.data.products_io` (`load_products` and `product_records`), which turns every missing value into `None` and numbers into plain Python values; the tests check the records against `product.schema.json`.

## Decision or next step

1. A teammate confirms the samples above and the 150-title check in the slice-quality note, then sets both notes to final.
2. Open a `contract-change` issue to add an `age_conflict` flag (specification age at least 2 years below the text age, or under 1 year while the text says 3 or more), so the age guardrail does not have to re-parse text. Until then B7 can call `min_age_years_from_text` itself.
3. Grow the curated brand lists (`single_word_brands`, `multi_word_brands`) and the aliases in `config/slice.yaml` as wrong or missing brands turn up; the 150-title check found 39 makers the rules miss.
4. Price per piece exists for about 13% of products, mainly puzzles; do not promise it for other categories.
