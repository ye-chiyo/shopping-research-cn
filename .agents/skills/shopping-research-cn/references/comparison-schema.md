# Comparison schema

Use the smallest relevant subset of these fields.

## Identity

- Brand
- Product name
- Full model/SKU/MPN/GTIN/ASIN
- Region/version
- Variant: capacity, size, color, connectivity, bundle
- Condition: new, open-box, refurbished, used

## Offer

- Retailer and seller
- Listing URL
- Observed timestamp and delivery region
- List price
- Public discount
- Conditional discounts and eligibility
- Shipping, tax, installation, required accessories
- Reproducible landed price
- Stock and delivery estimate

## Ownership and risk

- Return window and fees
- Warranty length and provider
- Invoice/receipt availability
- Recurring consumables, subscription, energy, and maintenance
- Compatibility constraints
- Known material issues and evidence type

## Evidence

- Manufacturer source for claimed specifications
- Independent measurement source when relevant
- Price-history source and date range when available
- Review record: exact product version, date, duration, usage context, buyer experience, recurring positives or defects, source URL
- Unknown or conflicting fields, source independence and last verification date

## Ranking

- Hard-gate result
- User priority order or explicit weights
- Requirement → comparable evidence and test conditions → pass/fail/unknown → consequence
- Scores only when anchored and sufficiently supported. Include sensitivity and nearest alternative
- Recommendation role: overall, value, alternative, or wait
