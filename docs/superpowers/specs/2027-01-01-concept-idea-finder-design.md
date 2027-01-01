# Find Gift Ideas By Exploring Concepts

Design agreed with Adrien on 2027-01-01. The map itself still needs a review.

## Goal

Help someone who has no gift in mind reach an idea they had not thought of. The Tag Explorer only
shows gifts already saved, along parent and child links built by hand. It becomes "Find ideas": the
user moves from concept to concept, optionally for a chosen recipient, and asks the AI for new ideas
where they stop.

The first version succeeds if a user can start from a person, follow a few concepts and save a new
idea without creating a tag.

Anti-goals: another list for users to maintain; a chat with the AI; navigation that needs the AI.

## The screen

"Find ideas" replaces the Tag Explorer page and the "Tags" menu entry.

```
Find ideas          For: [ Mom v ]

Path:  Cooking > Japanese cuisine            [Start over]

Narrower   [ Ramen ]  [ Knives ]  [ Tea ]
Related    [ Travel in Japan ]  [ Ceramics ]
Wider      [ Cooking ]

From your gifts
  Donabe clay pot                  [Plan for Mom]

New ideas           Budget: [ Any v ]        [+1] [+2] [+3]
  Ramen workshop for two           [Plan for Mom]  [Not for Mom]
```

- **Start.** With a recipient: their interests and the tags of gifts that got a rating of 4 or 5, then the
  broad themes. Always: the broad themes and the user's own top-level tags. The "New tag" button and
  the list of untagged gifts stay on this start page.
- **Move.** Every concept is a link. The path shows the steps taken, lives in the address, and
  follows the browser's back button.
- **From your gifts.** Accessible gifts with this concept or a narrower one. No AI needed.
- **New ideas.** The existing AI form (occasion, budget, hint, number of ideas). Without a recipient,
  the page asks to choose one instead. Hidden when no AI provider is set.
- **Keep or reject.** "Plan for Mom" saves the gift with the concept as a tag and creates a plan at
  the Idea step. "Not for Mom" is the existing dismissal, with its reasons.

## Rules

### The map of concepts

- Concepts are public tags. A tag gains a French name, links to related tags, a stable key and the id
  of its Shopify category.
- The map has 70 to 90 concepts: 10 to 12 broad themes with narrower concepts below them.
- It is drafted from the Shopify product taxonomy, release `v2026-11` (MIT license, English and
  French). Categories that make good gift themes are picked and regrouped. Their names are reused when
  they read naturally, and reworded when they sound like a shop shelf.
- Related links and concepts that are not products (workshops, travel, shows) are added by hand. They
  have no Shopify category.
- Every concept has at least two links of any kind.
- Adrien reviews the map before it ships.
- Only an admin can change a concept. Loading the map again never overwrites a change made by an admin.

### The user's own tags

- They stay private. A user attaches one to the map by choosing a concept as its parent, which the
  tag form already allows.
- Gifts with only unattached private tags do not appear under a concept. "From your gifts" is thin at
  first, which is accepted.

### AI ideas

- Same privacy rules and daily limit as today. Nothing is requested before a click.
- The current concept and the path are sent. The AI must stay within the concept, which takes
  priority over its instruction to vary the themes.
- Each new idea carries the current concept, even when the AI does not name it. The page shows only
  the pending ideas of that concept.
- An idea accepted under the name of a gift that already exists reuses that gift and leaves its tags
  unchanged, as today.

## Approaches

| Approach | Gains | Costs |
| --- | --- | --- |
| **Reviewed map, drafted from Shopify (chosen)** | Instant, works without AI, names in both languages | One review; niche concepts are missing |
| AI proposes concepts at each step | Unlimited, very specific | A wait and an AI request per click; unstable links |
| Links deduced from tags used together | Nothing to maintain | Empty for new users; leads back to known things |
| Shopify taxonomy used whole | No selection work | 14,600 shop shelves, no sideways links, no experiences |
| ConceptNet | Ready-made sideways links | General knowledge, over 9 GB, share-alike license |

## Out of scope

- AI ideas without a recipient.
- Automatic tagging of existing gifts: the next step, for which the Shopify ids are kept.
- Ready-made ideas attached to concepts, and AI-proposed concepts beyond the map.
- Creating a tag by typing it in the gift form.
