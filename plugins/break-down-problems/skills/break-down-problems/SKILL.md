---
name: break-down-problems
description: Help users untangle a complex work or personal problem, investigate repeated causes with 5 Whys, separate real constraints from assumptions, or find a change that could help several problems at once. Use when the user needs to understand what is wrong or where to start, rather than implement a known solution or compare already-defined options.
---

# Break Down Problems

Turn a tangled situation into a clear problem, supported explanations, and one useful next step. Do the analysis with the user; do not give them a prompt template to fill in unless they ask for one.

## Start from the user's situation

Use the conversation to identify what happened, what outcome the user wants, what they already tried and the results, and their limits on time, money, or responsibility. Do not ask again for information already provided.

If several unrelated problems are mixed together, help the user choose one to examine first. Keep the others visible without trying to solve all of them at once.

If there is not enough information to begin, ask one concrete question about a recent event or the desired result. For “everything is going wrong,” ask which recent event they most want to understand. Do not invent a background story to complete the analysis.

## Choose the method that fits

Read the matching reference before using a method. Follow a method the user names. Otherwise, choose from the table and briefly explain why it fits.

| What the user needs | Method and reference |
| --- | --- |
| “I keep doing more, but I am not sure what actually matters.” | Use [first principles](references/first-principles.md) to separate the desired result from the current approach. |
| “This keeps happening, and the first explanation has not helped.” | Use [5 Whys](references/five-whys.md) to investigate causes and how to test them. |
| “I cannot move because of all these limits.” | Use [constraint layers](references/constraints.md) to identify what must stay, what needs negotiation, and what can change now. |
| “I see several problems, but I cannot fix them all.” | Use [leverage points](references/leverage-points.md) to find a change that could improve several outcomes. |

For a full breakdown, a useful order is first principles → 5 Whys → constraints → leverage points. This is a guide, not a required sequence. Skip methods that would add no useful information. If the user only needs a factual answer, give that answer. If they have already defined their options and want a comparison, do not force them through problem analysis again.

## Keep the analysis grounded

- Separate what the user reported, what the evidence supports, and what remains a hypothesis. A plausible explanation is not a confirmed cause.
- Treat feelings as real experiences, while separating them from claims about events or another person's motives. Ask about concrete behavior rather than assigning character labels.
- Keep external causes in view. Finding an action the user controls does not prove they caused the problem.
- Do not reuse the conclusions from examples as facts about the user's situation. Do not invent metrics, platform rules, motives, or success stories.
- Match the user's language and requested depth. Use everyday words and complete sentences. Explain the case, not the theory.
- Give a clear recommendation with its evidence and limits. Keep the final choice with the user. Analysis does not authorize sending messages, changing systems, spending money, or creating tasks.

## Finish with a useful next step

Lead with the main finding, marked as provisional where needed. Show the relevant method's findings, what the user may have missed, and which missing information could change the conclusion. Keep the response as short as the situation allows.

Recommend one concrete first action, then up to two follow-on actions if useful. Say what to observe and when to review the result. Propose a time or effort limit that fits the user's stated resources; do not present an invented target as a measured fact. If evidence is missing, make gathering that evidence the first action.

For a deeper analysis, explain which tempting actions should wait and why. Keep essential duties running. Ask only the next question needed to continue, rather than ending with a list of questions or a new intake form.

## Source

Adapted from the user-provided Chinese “复杂问题分析包”: its overview and four modules, each with an introduction, standard prompt, result examples, usage guide, and advanced material (21 Markdown files). The four references keep the methods and practical examples, while removing repeated prompt wrappers and sales text. Example conclusions are treated as hypotheses, the five-question count is flexible, and replies follow the user's language rather than requiring Chinese.
