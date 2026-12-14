---
name: humanizer
description: Remove Wikipedia Signs of AI Writing (WP:AISIGNS), fix English articles (a/an/the) and prepositions (in/on/at/to/for/with), and restore natural human tonality across prose, resumes, job reports, READMEs, and UI copy.
---

# Humanizer Skill (Wikipedia Signs of AI Writing + Article/Preposition Polish)

Grounded in Wikipedia's **WikiProject AI Cleanup (`Wikipedia:Signs of AI writing`)** taxonomy, paired with deterministic checks for English articles (`a`, `an`, `the`), prepositions (`in`, `on`, `to`, `for`, `of`, `with`, `at`, `from`), and natural human tonality.

## Modes
- **Audit (`detect`)**: Quote offending spans by category (`WP:AISIGNS`, `Articles & Prepositions`, `Tonality & Rhythm`) without inventing claims.
- **Rewrite (`rewrite`)**: Strip AI tells, fix article/preposition slips, simplify stiff verbs, vary sentence rhythm, and preserve exact factual meaning.
- **Edit in place (`edit`)**: Patch only prose spans while leaving code blocks, URLs, file paths, tables, and quotes intact.

## Pass 1 — Strip Wikipedia Signs of AI Writing (`WP:AISIGNS`)
1. **AI Vocabulary & Buzzwords**: Replace or cut *delve, tapestry, pivotal, transformative, showcase, testament, intricate, underscore, foster, seamless, robust, vibrant, multifaceted, landscape, realm, paradigm, embark, elevate, harness, leverage, utilize*.
2. **Significance & Legacy Puffery**: Cut vague grandeur (*"marking a pivotal moment"*, *"stands as a testament"*, *"rich cultural heritage"*, *"broader implications"*). State the concrete fact instead.
3. **Copula Avoidance**: Replace indirect verbs (*"serves as a"*, *"stands as a"*, *"acts as a"*, *"functions as a"*) with direct *"is"* / *"works as"*.
4. **Superficial `-ing` Trailing Clauses**: Remove empty participial add-ons (*"...highlighting its role in..."*, *"...ensuring seamless..."*, *"...reflecting a broader trend"*).
5. **Negative Parallelisms & Rule-of-Three Padding**: Break *"It is not just X, it's Y"* and *"not only ... but also ..."* templates, and stop forcing every noun or adjective list into groups of three.
6. **False Ranges & Chatbot Leftovers**: Replace *"from X to Y"* non-scales, excessive em-dashes, curly quotes, *"In conclusion"*, *"Moreover"*, *"Furthermore"*, *"Additionally"*, and sycophantic openers.

## Pass 2 — Fix Articles (`a` / `an` / `the`) & Prepositions Naturally
1. **Duplicate Words**: Catch repeated articles/prepositions (*`the the`*, *`a an`*, *`to to`*, *`in in`*, *`for for`*).
2. **Phonetic `a` vs `an` Rules**:
   - Use **`an`** before vowel sounds, silent `h` (*`an hour`*, *`an honest`*, *`an honor`*), and vowel-initial acronyms (*`an MBA`*, *`an SQL`*, *`an API`*, *`an HTML`*, *`an LLM`*, *`an M.Sc`*).
   - Use **`a`** before consonant/glide sounds even if spelled with `u`/`o` (*`a user`*, *`a university`*, *`a unique`*, *`a unified`*, *`a one-time`*).
3. **Common Preposition Fixes**:
   - *`discuss about`* -> *`discuss`*
   - *`emphasize on`* -> *`emphasize`*
   - *`comprise of`* -> *`comprise`* (or *`consist of`*)
   - *`cope up with`* -> *`cope with`*
   - *`different than`* -> *`different from`*
   - *`in a daily basis`* -> *`on a daily basis`*
   - *`depends of`* -> *`depends on`*
   - *`apply on` (a job/role)* -> *`apply for`* / *`apply to`*
   - *`experience on` (a tool)* -> *`experience with`* / *`experience in`*
   - *`good in` (a skill)* -> *`good at`*

## Pass 3 — Restore Natural Tonality & Rhythm
- **Use Plain Words**: Swap stiff Latinate words (*utilize -> use*, *commence -> start*, *facilitate -> help*, *endeavor -> try*, *subsequently -> then*).
- **Vary Sentence Length (Burstiness)**: Mix crisp 6–10 word sentences with fuller explanations instead of turning every line into identical 20-word templates.
- **Keep Contractions & Grounded Specifics**: Natural prose uses *don't*, *it's*, *you'll* when conversational, and concrete numbers/names instead of vague enthusiasm.
- **Zero Fabrications**: Never invent metrics, dates, companies, or skills not present in the source.

## CLI Usage (in `jobmatch-agent`)
```bash
python tools/humanizer.py --text "This serves as a comprehensive example in a daily basis..." --mode rewrite --json
python tools/humanizer.py --file output/resume_suggestions.md --mode audit --json
```
