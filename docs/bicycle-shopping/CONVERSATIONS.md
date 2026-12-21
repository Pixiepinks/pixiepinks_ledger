# Synthetic customer conversation examples

These describe the implemented control/state transitions. They are not live sends or invented production evidence. The actual configured product names, prices, questions, image URLs and voice recordings remain authoritative. Example amounts match the controlled test catalogue (LKR 45,000 per bicycle; optional greasing LKR 1,800 per bicycle).

## Older age question, genuine correction, identical answer

1. Customer chooses **Boy**, then **Over 11 years** on delivered preference questions.
2. The reviewed 26-inch recommendation group is displayed with Select bicycle / Another age / Previous bicycles / Shopping cart / other controls. No product is in the cart.
3. Customer returns to that genuine older age question and selects **4 years**. Its original token, provider context and option are verified against the retained preference receipt.
4. The active preference becomes Boy / 4 years and the reviewed 16-inch group is displayed.
5. Repeating the identical 4-year answer causes no change and no duplicate product batch.
6. A forged token, unrelated context or old product-selection list is ignored; this exception applies only to genuine preference receipts before confirmation.

## Boy to girl; multiple groups; return to history

1. Boy / 4 years → view bicycles. Another age → 8 years → view the next group. Another age → Over 11 years → view a third group.
2. Previous bicycles → Boy / 4 years restores controls for the original accepted cards without resending them.
3. Switch boy/girl → Girl routes through the configured girl-age question. Choosing 8 years displays that reviewed group. Old boy-age data is not assigned to the girl branch by accident.
4. Choose size can explicitly browse an existing smaller/larger recommendation branch while keeping the stated child's age separate. Catalogue size and fit still need review; an age guide is not a physical-fit guarantee.

## Two children, quantities and services

1. Select bicycle → choose the delivered 16-inch product for Boy / 4 years → Greasing Yes.
2. Cart updated: Add another bicycle / Shopping cart / Complete checkout.
3. Add another → Switch boy/girl → Girl → 8 years → Select the delivered 20-inch product → Greasing No.
4. Shopping cart shows both child-specific lines. Select line 1 → Quantity → 2.
5. Summary: first bicycle 2 × 45,000 plus 2 × 1,800 greasing; second bicycle 1 × 45,000 with no greasing; delivery FREE; total **LKR 138,600**.
6. Remove deletes only the selected cart line. Replace retains the original until a newly selected product/service choice is completed. An old or repeated capability cannot add/remove/replace twice.

## Complete checkout and immutable purchase boundary

1. Complete checkout revalidates product/variant identity, availability, aggregate quantities and current catalogue prices, then collects one local delivery address/name/phone set. Purchaser WhatsApp remains the original conversation, including international purchasers.
2. The customer reviews all products, quantities, independent service charges, free delivery and total. If stock/price changes before confirmation, progression pauses for review; it is not silently accepted.
3. Confirm order freezes the complete quote. The existing invoice worker generates one combined PI, verifies permanent encrypted archival, sends one guarded PDF, and then continues the existing payment voice. The separate bank image is omitted only if replacement is explicitly enabled and that PDF was accepted.
4. New browsing answers do not alter the confirmed quote or the issued PDF. Staff must review later changes using the existing revision workflow.
5. A slip is unverified evidence. Only independent receipt verification allows a final paid invoice. The canonical order and original PI/final INV remain associated; repeated requests do not create duplicate orders or documents.

## Assistance, pause and uncertain outcomes

- Staff assistance retains the cart and pauses automatic questions. Existing staff takeover does the same even during browsing.
- Resume is an explicit existing staff action, with the existing ownership/flow guards. A new answer cannot restart a taken-over flow.
- A correction received between claim and completion is retained. It can apply after a known successful send; it cannot cause an uncertain submission to be replayed. Takeover retains it for review instead.
- A SENDING/UNCERTAIN message is never automatically resent. Staff inspect history and use the existing safe controls rather than clearing a claim.

## Languages

New navigation, service choices and cart/delivery prompts have English, Sinhala and Tamil forms. Examples of native controls include:

| Meaning | Sinhala | Tamil |
| --- | --- | --- |
| Shopping cart | සාප්පු කරත්තය | வாங்கும் கூடை |
| Another age | වෙනත් වයසක් | வேறு வயது |
| Staff assistance | කාර්ය මණ්ඩල සහාය | ஊழியர் உதவி |
| Complete checkout | ඇණවුම සම්පූර්ණ කරන්න | ஆர்டரை முடிக்கவும் |

Saved initial questions and audio follow their configured language; no translated recording or provider template is fabricated.
