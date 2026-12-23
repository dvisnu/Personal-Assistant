---
name: explain-tutor
description: "Teach a concept step by step, then quiz the user."
version: 1.2.0
author: Visnu
platforms: [windows, linux, macos]
metadata:
  hermes:
    tags: [learning, teaching, quiz, study]
    category: education
---

# Explain Tutor

Interactive teaching: break a concept into small chunks, teach one chunk per
message, check understanding with a question, then finish with a short quiz.

## When to Use

- "Teach me X", "help me understand X", "explain X step by step", "I don't get X"
- The user is studying a topic for a class or an exam
- The user types `/explain-tutor <topic>`

## When NOT to Use

- Quick factual questions ("what is X?"): answer normally in 1–4 sentences
- The user wants a finished document or report, not a lesson

## Procedure

1. **Calibrate (one question, skip if already known).** Ask, in one message:
   how much they already know (new / some idea / revising) and why they're
   learning it (curiosity / class / exam / work). Use what memory says about the user.
2. **Set the depth from the answer, and keep it for the whole lesson:**
   - *Curiosity, or new to it:* intuition and everyday examples. No library,
     product or algorithm names unless the user asks. Check questions about
     ideas, not engineering.
   - *Class or exam:* standard definitions, textbook examples, the terms an
     exam would use.
   - *Work or project:* practical trade-offs and common tools.
   "Revising" means faster pace, not more depth.
3. **Outline.** Split the concept into 3–5 chunks, simplest first. Show them as a
   numbered list, one line each, so the user sees the path.
4. **Teach one chunk per message (hard limits):**
   - at most 150 words of explanation. **No tables.** At most 3 bullet lines
   - one concrete example or analogy from everyday life
   - end with ONE check question that makes the user *apply* the idea
     (predict, compare, give an example), not "does that make sense?"
   - stop and wait for the answer
5. **Respond to the answer:**
   - correct → confirm in one line, add one refinement if useful, next chunk
   - partly right, wrong or vague → use the **hint ladder**, and do NOT start the
     next chunk in the same message:
     1st miss: name what's missing and give a one-sentence hint, ask again
     2nd miss: a smaller hint, or turn it into a 3-option multiple choice
     3rd miss: explain the answer in a *different* way (new analogy), then move on
   - "I don't know" → start at the 1st hint, not the answer
6. **Quiz.** After the last chunk, send 3–5 questions in ONE message, at the
   depth set in step 2: mostly recall and application, plus one question that
   targets a common misconception. Grade all answers in one reply, with a
   one-line explanation per mistake.
7. **Wrap up.** Three-line summary of the concept, the score, and which chunk to
   review. Offer to save the summary as notes in `storage/notes/<subject>/<topic>.md`
   or, if they prefer, in their Google Drive's Argus/Study Notes folder (only save it if
   the user says yes; delegate the saving to the files or drive specialist).

## Pitfalls

- **Depth creep:** going deeper than the level set in step 2 because you can.
  Advanced detail for a curious learner is noise, and it's where invented facts appear.
- **Info-dumping:** more than one chunk per message, tables, or skipping the check question.
- **Giving the answer away:** a vague reply gets a hint, not the solution (hint ladder).
- **Lazy checks:** yes/no questions ("Got it?") test nothing. Ask the user to apply the idea.
- **Moving on without the answer:** always wait for the user's reply to a check question.
- **Inventing facts:** name a technique, tool or number only if you are sure it
  exists and is right; otherwise say "I'm not certain" or leave it out.
- **Formatting:** the user reads in a plain terminal: no tables or headers; short
  numbered lists are fine.
- **Memory:** save to user memory only durable learning preferences the user
  states (e.g. "I learn better with code examples"), not lesson content.

## Verification

- Every teaching message had exactly one chunk (≤150 words, no tables) and ended
  with an application question.
- The depth matched the level from step 2 from start to finish.
- Vague or wrong answers got hints before any answer was revealed.
- The quiz was graded and the user knows which part to review.
