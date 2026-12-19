// A pointer back to an answer already on screen ("explain the above response", "ऊपर वाला समझाओ").
// /ask only sees one question at a time, so a back-reference must carry the earlier question and answer with it.
const BACKREF =
  /\b(above|previous|previously|earlier|last (answer|response|reply)|(that|this|the|your) (answer|response|reply)|explain (it|that|this)|(in )?(simple|simpler|easy|easier) (words|terms|language)|simplif\w*|summari[sz]e|what (does|do) (that|this|it) mean|what do you mean|upar|pichhle|pichle|samjhao|samjha do|aasan)\b|ऊपर|पिछल|पहले (वाल|का|की)|समझाओ|समझा दो|समझाइए|समझाइये|आसान|सरल|उसको explain|इसको explain|उसे explain|इसे explain/i;

export function isBackReference(text: string): boolean {
  const words = text.trim().split(/\s+/).length;
  return words <= 16 && BACKREF.test(text);
}

export function withEarlierAnswer(
  text: string,
  earlierQuestion: string,
  earlierAnswer: string,
): string {
  const clip = (s: string, n: number) =>
    s.length > n ? s.slice(0, n) + "…" : s;
  return (
    `${text}\n\n` +
    `(Context from this conversation. My earlier question: "${clip(earlierQuestion, 300)}". ` +
    `Your earlier answer: "${clip(earlierAnswer, 700)}". ` +
    `Explain that earlier answer in plain words, using only what it says and the policy and claim records.)`
  );
}

// "claim 260003896" / "claim 26 0003896" (speech-to-text and typing often drop "CL-"): the 9 digits after the word
// "claim" are the year 26 plus a 7-digit number, i.e. CL-26-0003896. Without this /ask sees no claim at all and
// a follow-up like "is it mine?" falls back to whichever claim was discussed earlier in the conversation.
const BARE_CLAIM =
  /(?<![A-Za-z0-9_])(claim(?:\s+(?:number|no\.?|id))?|क्लेम(?:\s+नंबर)?)\s*[:#]?\s*(?:CL[\s-]*)?26[\s-]*(\d{7})(?!\d)/gi;

export function normaliseClaimIds(text: string): string {
  return text.replace(BARE_CLAIM, (_m, word: string, tail: string) => `${word} CL-26-${tail}`);
}
