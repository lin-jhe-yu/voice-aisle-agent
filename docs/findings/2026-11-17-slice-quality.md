# Slice quality: the 10 Toys & Games sub-categories
Issue: [A4]   Owner: Diana (dianachen1013)   Date: 2026-11-17   Status: final (updated 2026-11-19 after review: price parsing, brand rules, piece counts; manual check confirmed by Diana on 2026-11-20)

## Question

What does the built products table look like (size, coverage, flags, duplicates), and what is wrong with the products in it?

## Method

- `python -m voice_aisle_agent.data.build_products` on the raw CSV (`marketing_sample_for_amazon_com-ecommerce__20200101_20200131__10k_data.csv`, 10,002 rows). The numbers are in `notebooks/01_ingest_toys.ipynb`, whose last cell checks them against `docs/EDA_SUMMARY.md`.
- Manual check: 15 random titles per sub-category (`data/processed/manual_review_sample.csv`, seed 7, 150 titles).
- Claude wrote a first-pass verdict for each of the 150 titles; Diana (dianachen1013) read all 150 on 2026-11-20 and confirmed them, with one change (#11, a bulk classroom art set, moved from borderline to not a toy). Titles were judged from the title, price, and parsed age; no product page was opened.

## Result

### Size and coverage (3,765 products)

| Sub-category | Rows |
|---|---|
| Games & Accessories | 645 |
| Arts & Crafts | 539 |
| Stuffed Animals & Plush Toys | 495 |
| Learning & Education | 377 |
| Puzzles | 364 |
| Toy Figures & Playsets | 358 |
| Dolls & Accessories | 313 |
| Baby & Toddler Toys | 257 |
| Play Vehicles | 210 |
| Building Toys | 207 |

| Field | Percent of rows |
|---|---|
| price parsed | 99.5 |
| features text (About Product, cleaned) | 96.5 |
| minimum age | 78.3 |
| price, features, and age all present | 78.0 |
| brand (best effort) | 54.2 |
| piece count (from the title only) | 13.2 |
| ASIN | 100.0 |

Flags: 36 `price_outlier` (35 above $200, 1 below $1) and **20** `price_missing`. All rows are kept.

The 20 missing prices are not numbers: 9 say "Total price:", 4 are empty, 3 say "from N sellers", 2 say "Currently unavailable.", and 2 are shipping text. The first version of the build took the first number anywhere in the text, so "from 4 sellers" became $4 (and one puzzle got a price per piece of $0.01); a review caught it, and the price must now start with a dollar sign.

### Duplicates

9 titles repeat after normalizing (18 rows); 52 groups share their first 40 characters. Low enough to ignore for now; nothing is deduplicated.

### Manual check of the 150 titles (confirmed)

113 of 150 titles (75%) have no problem. **11 (7%) are not toys** and **10 (7%) are borderline**; 5 are in the wrong sub-category, and 11 have a minimum age that is wrong (6) or needs checking against the specification (5).

| Sub-category | OK | Not a toy | Borderline | Wrong sub-category | Age wrong | Age check |
|---|---|---|---|---|---|---|
| Arts & Crafts | 11 | 3 | 0 | 0 | 1 | 0 |
| Baby & Toddler Toys | 11 | 0 | 2 | 2 | 0 | 0 |
| Building Toys | 13 | 1 | 0 | 0 | 1 | 0 |
| Dolls & Accessories | 12 | 0 | 0 | 1 | 1 | 1 |
| Games & Accessories | 11 | 1 | 1 | 0 | 2 | 0 |
| Learning & Education | 9 | 3 | 3 | 0 | 0 | 0 |
| Play Vehicles | 10 | 1 | 3 | 0 | 1 | 0 |
| Puzzles | 13 | 0 | 1 | 1 | 0 | 0 |
| Stuffed Animals & Plush Toys | 9 | 1 | 0 | 1 | 0 | 4 |
| Toy Figures & Playsets | 14 | 1 | 0 | 0 | 0 | 0 |
| **Total** | **113** | **11** | **10** | **5** | **6** | **5** |

Learning & Education and Play Vehicles hold most of the non-toys and hobby items (globes, a guitar, a DVD, model train track, a slot car, a model kit). Every title with a problem, by the row number (#) in `manual_review_sample.csv` counted from 1:

| # | Verdict | Sub-category | Title | Why |
|---|---|---|---|---|
| 8 | Not a toy | Arts & Crafts | Ivy Lane Design Not-Aplicable Chalkboard Clips, Mini Circle, 10-Count | Decor chalkboard clips (party/office supply). |
| 10 | Not a toy | Arts & Crafts | Trends International NHL Nashville Predators HG - Mobile Wallet | NHL phone wallet sticker; not a craft or toy. Age 4 is also odd. |
| 11 | Not a toy | Arts & Crafts | Center Enterprise CE6779 READY2LEARN Giant Creative Art Set (Pack o... | Bulk classroom art supply set (6 packs); a supply, not a toy. |
| 41 | Not a toy | Building Toys | LEGO Large Storage Head, Yellow, Girl | LEGO storage container; age 14 is also odd. |
| 61 | Not a toy | Games & Accessories | Playing Canasta Makes Me Happy Card Games TShirt | T-shirt. |
| 80 | Not a toy | Learning & Education | Unique Art 13-Inch by 9-Inch Blue Lapis Ocean Table Top Gemstone Wo... | $109.99 gemstone table-top globe (home decor). |
| 81 | Not a toy | Learning & Education | American Educational Faulting And Folding DVD | Geology DVD. |
| 90 | Not a toy | Learning & Education | Yamaha C40 GigMaker Classical Acoustic Guitar Package | $136.43 Yamaha classical guitar package (real instrument). |
| 96 | Not a toy | Play Vehicles | Hot Wheels Wild Racer Pencils, Party Favor | Hot Wheels themed pencils (party favor). |
| 131 | Not a toy | Stuffed Animals & Plush Toys | Wildkin 40210 Paisley Olive Kids 12 Inch Backpack, Pack 'n Snack | Kids' backpack. |
| 138 | Not a toy | Toy Figures & Playsets | AQUARIUS Star Wars Luke Skywalker Action Figure Funky Chunky Magnet | Fridge magnet; age 14 also odd. |
| 22 | Wrong sub-category | Baby & Toddler Toys | Yellies! Frizz; Voice-Activated Spider Pet; Ages 5 & Up | Voice-activated spider pet, age 5+; not a baby/toddler toy. |
| 27 | Wrong sub-category | Baby & Toddler Toys | Super Wings - Transforming Bello Toy Figure / Plane / Bot / 5” Scale | Transforming toy figure; belongs in Toy Figures, not Baby & Toddler. |
| 56 | Wrong sub-category | Dolls & Accessories | DREAM COLLECTION Play Food Basket - 40Piece | Play food basket is pretend play, not a doll accessory. |
| 106 | Wrong sub-category | Puzzles | Chenille Kraft Wonderfoam Foam Hopscotch Mat, Set of 14 | Foam hopscotch mat is active play, not a puzzle. |
| 134 | Wrong sub-category | Stuffed Animals & Plush Toys | KIDS PREFERRED Beatrix Potter Peter Rabbit Jack-in-The-Box | Jack-in-the-box is not a stuffed animal (Baby & Toddler). |
| 17 | Borderline | Baby & Toddler Toys | Artful Playdate Superpower Boys Playdate in a Box | Vague 'playdate in a box'; can't tell what it is from the title. No age. |
| 25 | Borderline | Baby & Toddler Toys | Singing Machine Kids Candy House Portable Bluetooth Sing-Along Spea... | Kids' Bluetooth karaoke speaker; electronics more than a toddler toy. No age. |
| 66 | Borderline | Games & Accessories | Playmat Tube - Monster Protectors Prism-shaped Play Mat Tube - Won'... | Storage tube for a card-game playmat; accessory, not a toy. |
| 77 | Borderline | Learning & Education | hand2mind Plastic Rainbow Fraction Tower Linking Cubes, Math Manipu... | $164.95 bulk classroom math kit (15 sets); teaching supply. |
| 85 | Borderline | Learning & Education | Estes Wizard Rocket (Pack of 3) | Model rockets (hobby, needs adult supervision). No age; safety relevance. |
| 87 | Borderline | Learning & Education | Wild Wood Illuminated Geographic World 12" Desk Globe with Stand, L... | $99.57 illuminated desk globe; educational decor. |
| 91 | Borderline | Play Vehicles | Kato USA Model Train Products V7 UNITRACK Double Crossover Track Set | Model-train track piece ($72.99); hobby item. No age. |
| 94 | Borderline | Play Vehicles | Scalextric Jaguar E Type Union Jack 1:32 Slot Race Car C3878 | 1:32 slot race car (hobby). min_age 0.67 (8 months) is clearly wrong. |
| 100 | Borderline | Play Vehicles | Maisto Assembly Line Lamborghini Aventador Roadster Die Cast Model... | Die-cast model kit to assemble (hobby). No age. |
| 120 | Borderline | Puzzles | Hygloss Products 10Piece White Blank Poster Puzzle - 22 X 28 Large... | Blank white poster puzzles for DIY/classroom, 10-pack. |
| 13 | Age wrong | Arts & Crafts | Crayola Twistables Colored Pencils Coloring Set, Gift Age 3+ - 30 C... | Title says Age 3+ but min_age is 0.25 (3 months). Likely months/years mix-up in the spec. |
| 42 | Age wrong | Building Toys | Cra-Z-Art Magcreator Set (62 Piece) | 62-piece magnetic building set with min_age 0.5; magnets are a hazard for babies. Check the spec text. |
| 59 | Age wrong | Dolls & Accessories | Olivia's Little World 18" Doll Furniture / Polka Dots Princess Coll... | Doll bunk-bed furniture with min_age 3 months; not a baby product. |
| 64 | Age wrong | Games & Accessories | The Color Monster Childrens Game | The Color Monster is a preschool game (about 3+), but min_age is 12. |
| 74 | Age wrong | Games & Accessories | Mighty Beanz Flip Track - Teeter Totter | Mighty Beanz track with min_age 0; small collectible beans, should be older (5+). |
| 102 | Age wrong | Play Vehicles | Mercedes-Amg C 63 DTM P. Di Resta, No.3 | Collectible 1:43 DTM race-car model with min_age 3 months. |
| 53 | Age check | Dolls & Accessories | Anico Well Made Play Doll for Children Life Size Sweetie Mine, Afri... | 43-inch life-size doll with min_age 1 month; plausible but worth checking the source. |
| 124 | Age check | Stuffed Animals & Plush Toys | Crayola 12" Deluxe Color ’N Plush Puppy - Draw, Wash Reuse | Plush you draw on with markers, min_age 3 months; the markers make that unlikely. |
| 125 | Age check | Stuffed Animals & Plush Toys | MerryMakers Henry & Leo the Lion Plush Doll, 15-Inch | Plush with min_age 0; plausible for plush, but confirm in the spec. |
| 126 | Age check | Stuffed Animals & Plush Toys | Wild Republic Cheetah Baby Plush, Stuffed Animal, Plush Toy, Gifts... | Plush with min_age 0; plausible for plush, but confirm in the spec. |
| 129 | Age check | Stuffed Animals & Plush Toys | Wild Republic T-Rex Plush, Dinosaur Stuffed Animal, Plush Toy, Gift... | Plush with min_age 0; plausible for plush, but confirm in the spec. |

The sample also showed brand problems, recorded in the extraction note.

## Decision or next step

1. No rule-based exclusion for non-toys (decision recorded in `docs/PLAN.md`). Use the odd items as adversarial cases in B12 (for example a guitar or a T-shirt returned for a "toy" request).
2. The age guardrail (B7) needs the second age source from the extraction note: 6 of 150 parsed ages are clearly wrong (for example "Age 3+" pencils parsed as 3 months, a preschool game parsed as 12 years), and items with a minimum age near 0 (plush, die-cast models, doll furniture) need explicit handling.
3. Re-run the build and this check whenever `config/slice.yaml` changes.
