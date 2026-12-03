# Calculate grocery inflation from receipts

Start with a purchase you can recognise, such as eggs. In the [receipt lines](../data/receipts_ground_truth.csv), find the egg purchase and follow its description through the [item map](../data/item_map.csv). Food purchases go into the basket. Tax, non-food goods and other exclusions are recorded separately.

Pool food spending across the receipts. Divide each category's spending by total food spending to get its weight. Eggs account for about 0.75% of this basket after the project's allocation of unclassified food spending.

Read the egg price index for October 2025 and October 2026. The earlier month is missing from the source and uses the geometric mean of the adjacent months. Divide the later index by the earlier one and subtract one. Egg prices fell by about 15.68%.

Multiply that price change by the egg spending share. Eggs reduced the basket's inflation by about 0.12 percentage points. Repeat for every category and add the contributions to get 2.69%. Compare with the published food-at-home rate of 2.50%. Use the underlying numbers when subtracting because the displayed rates are rounded.

Try changing the egg share in the app. Predict which direction the estimated inflation rate will move before you recalculate. Then open the [gap table](../outputs/gap_decomposition_2026-10.csv) and explain why eggs lowered the basket's inflation yet increased its gap against national weights.
