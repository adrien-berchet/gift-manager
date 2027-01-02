# Public Gift Lists: Design

Date: 2027-01-01.

## Intent

Let a Gift Manager user publish a list of gifts for a birth, a wedding or any other occasion, and
let guests without an account say which gift they take care of. Two guests must never buy the same
gift, and a guest must never have to create an account.

## Goals

- A guest opens a secret link and sees the gifts, what is left and the shop links, without typing
  anything.
- A guest reserves a gift with a name and an email address, confirmed once per list.
- Every gift has a quantity (1 by default). Guests cannot reserve more than what is left.
- A gift is a general idea (no link), one exact product, or a product given as an example.
- The organizer sees who offers what, or chooses not to know until a date or the closing.

## Non-goals

- Collecting money. The pages only show the payment details of the organizer.
- Protecting the surprise from an organizer who opens their own link in a private window.
- Email to the organizer about reservations.

## Approaches

1. **Extend the wishlist.** Rejected: its owner must never learn that a wish is claimed, a wish has
   a single claimer, and claiming needs a friend with an account.
2. **Use gift plans.** Rejected: a plan belongs to the giver and needs an account.
3. **Own module, like Secret Santa (chosen).** Secret links, standalone pages and emails follow the
   same patterns, and the existing rules stay as they are.

## Slices

1. **Reserve** (described below).
2. **Contribute** (described below): bank details or a payment link, promised and received amounts.
3. **Connect** (described below): a list managed by two people, received gifts and thank-yous, copied wishes, quick
   capture, gift plans of guests who have an account.
4. **Complete**: photos, QR code, one reminder to the guests who did not buy yet.

## Slice 1

### Data (`gift_manager/public_lists/models.py`)

- `PublicList`: organizer, kind, title, date, welcome text, encrypted delivery address, currency,
  link token, surprise and its end date, status (draft, open, closed).
- `PublicListItem`: title, description, link and whether it is only an example, quantity, price,
  section, priority, and whether it was removed from the list.
- `PublicListGuest`: name, encrypted email address, keyed digest of the address (to find a guest
  again, since the encryption is not deterministic), personal page token, confirmation date.
- `PublicListReservation`: guest, item, quantity, message, end of the hold, confirmation date,
  bought. A cancelled reservation is deleted.
- `PublicListEmail`: one row per email of the last day, to limit them.

### Reserving

- Reserving holds the gift for 24 hours and sends an email. Its link opens the personal page of the
  guest, where a button confirms: opening the link is not enough, because some mail services visit
  the links they receive.
- What is left is computed from the reservations that are confirmed or still held, never stored. The
  row of the item is locked while a reservation is made or changed.
- After 24 hours the gift is free again. The link still confirms while enough is left.
- A browser that used the personal page of a confirmed guest stays known for the list, so its next
  reservations need no email. A logged-in user with a verified address needs none either.
- A guest who did not get the email, or mistyped their address, asks again from the same browser:
  the new request replaces the first one. From another browser, the same request counts once.
- Anyone may type the address of someone else, so the guest checks their name when they confirm.
- An address that is already known to the list gets the same answer as a new one, and its
  reservation waits for a confirmation like any other.
- On their page, guests change a quantity, cancel, say that a gift is bought, and read the delivery
  address, which is shown only once their email address is confirmed.

### Changing a shared list

Reducing a quantity below what is reserved, or removing a gift, is always allowed. Reservations are
kept and their guests get an email. With the surprise on, nothing tells the organizer that the gift
was reserved.

### Privacy

- Guest pages: no store, no index, and no path in the referrer.
- Guests see what is taken, never by whom. The organizer never sees the email addresses.
- The email addresses are erased six months after the list is closed, by the daily run.
- The emails are limited per list, per address and per visitor, counted in the database because the
  cache may be local to each process.

## Slice 2

### Data

- `PublicList`: encoded IBAN, account holder and payment link. An IBAN needs its holder, because
  banks compare both before a transfer.
- `PublicListItem`: whether it accepts contributions (off by default, for a quantity of 1 only).
  Without a price it is a pot: any amount, nothing to buy.
- `PublicListReservation`: a contribution is a reservation with an amount and a quantity of 0, so
  holds, confirmations and personal pages work the same way. `bought` then means that the guest sent
  the money, and `received` that the organizer got it.

### Contributing

- A guest promises an amount, confirms their email address, then sees the payment details and a
  reference to copy into the transfer. Gift Manager never handles the money.
- Nobody can contribute while the list has no payment details; the organizer sees a warning.
- A gift is either bought whole or funded. The first promise closes the purchase, and the other way
  around.
- Promises count as soon as they are held, like quantities, so that guests never promise more than
  the price together. Unconfirmed ones lapse after 24 hours.
- The guest can change or cancel a promise until the money is sent. They can then promise again.
- The organizer says what they received, and cancels a promise that was never paid: its guest gets
  an email. Nothing received can be cancelled.
- A price change keeps the promises as they are. So does a gift that stops taking contributions: it
  says so, and takes neither a purchase nor a contribution until the organizer allows them again.

### What is shown

- Guests and organizer see the promised sum, the received sum and what is left to fund.
- With the surprise on, the organizer sees and does nothing about contributions. Guests only see the
  promised sum.
- The payment details stay on the page of a guest who still has to pay after the list is closed.

## Slice 3

### A list managed by two people

- The organizer chooses one of their friends (`PublicList.co_organizer`). Both do the same things,
  except that only the organizer chooses the other one and deletes the list. The co-organizer can
  leave. Ending the friendship ends the sharing, like for the other objects.
- The levels of the existing sharing (viewer, editor, owner) are not used: a list that is
  managed by two people needs a single right, and guests already see the list by its link.
- The surprise is a setting of the list: it hides the reservations from both.

### Received gifts and thank-yous

- Both kinds of reservations can be marked as received. It adds an entry to the received gifts of
  the organizer who says so, with the name and message of the guest, and the title of the list as
  the occasion. Received gifts are private to one account, so the entry is not duplicated.
- The list shows to both organizers whether the thank-you is sent.
- Taking the reception back deletes the entry. Only its owner can, and not once it holds a
  thank-you or a reaction, which would be lost.
- When its owner no longer manages the list, the entry stays in their log but the list no longer
  tells anything about it, nor changes it.
- The guest can no longer change nor cancel what was received, and is not told about later changes
  of that gift.

### Filling a list

- A wish and a captured product open the form of a new gift, prefilled. The page that chooses the
  list is skipped when there is only one, and leads to a new list when there is none.
- The copy of a wish is independent. The application cannot warn that a friend already claimed the
  wish, since its owner must never know it.
- A price is only copied when the list is in the currency of the user.

### Gift plans of the guests

- On their own page, guests who are logged in open the form of a new gift plan, prefilled with the
  gift, the amount and the date of the list. The plan is theirs and does not follow the reservation.
- The recipient is filled in when the organizer is one of their contacts or friends. Otherwise it
  stays empty: the link of a list must not tell whose account it belongs to.
