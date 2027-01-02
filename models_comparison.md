# One film, four models

The same folder was given to four models, one after another, with the same first request: "using the trip-film skill, make me
a full film from this folder". Then their questions were answered and changes asked for until the film was good. The part of the
user was played by another AI agent (Claude), which also passed on the remarks of the real owner of the pictures.

**Material.** 19 photos and 12 videos (51 minutes) from a phone and a drone, taken on two days at one place. All files carry
GPS coordinates; the places and the route on the maps were worked out from them. The result is a film of 2–3 minutes in 1080p
with maps, captions, free music and a closing picture.

**When.** January 2027. Claude worked in Claude Code, the others in OpenCode.

## Result

| | Claude Opus 5.5 | DeepSeek V4.1 Flash | GPT-6.1 Terra | Gemini 4 Hydrogen |
|---|---|---|---|---|
| Cost | subscription; about $3.80 at API prices | free in OpenCode; about $0.12 at OpenRouter prices | $0.65 | $1.22 |
| Steps before the final render | 80 | 159 | 86 | 44 |
| Drafts | 8 | 6 | 4 | 3 |
| First draft | good | good choice of shots | weakest: a wrong map, an important place missing | best |
| Strong side | strictest judge of the pictures | almost free | cleanest captions and messages (in Ukrainian) | found the most interesting subjects by itself |
| Weak side | the most expensive | gives high marks to too much | an audible cut in the music | took the wrong one of two voices at first |
| Video rated 4 or 5 out of 5 | 25% | 63% | 50% | 37% |

All four reached a finished film without technical faults.

## Time the model itself needed

Minutes of thinking and writing only. Running commands, encoding video and waiting for answers are left out: they do not
depend on the model.

| | Claude Opus 5.5 | DeepSeek V4.1 Flash | GPT-6.1 Terra | Gemini 4 Hydrogen |
|---|---|---|---|---|
| Looking at the material, agreeing on the story | 2.8 | 9.4 | 0.8 | 0.6 |
| Edit list up to the first draft | 0.4 | 0.8 | 0.8 | 1.0 |
| Changes up to the final render | 4.9 | 7.0 | 4.4 | 2.3 |
| **All, with the preparation** | **9.1** | **17.8** | **6.4** | **4.4** |

## Which one to take

- The best film at the first try, with the fewest corrections: Gemini 4 Hydrogen.
- The lowest price, when some more rounds do not matter: DeepSeek V4.1 Flash.
- **The model must be able to see pictures.** A model whose access to pictures did not work invented the whole shot log and made
  a film from it. Since then the skill tests the eyes of the model first and makes no film without them.

## How far to trust this

- One run per model on one folder. Another run or other material may turn out differently.
- The quality is the opinion of one viewer and of the agent that played the user, not a measurement. That agent was a Claude
  model too, and it also wrote this page.
- The runs were not quite equal. The skill was improved between them, and for Claude also in the middle of its run, which cost
  it some of its drafts. The remarks differed too, because the drafts did.
- After these runs the skill learned to warn about audible cuts in the music, voices cut short and marks that are too
  generous, so some of the weak sides above should show less now.
- Prices are those of January 2027.
