const LIMIT = 600;
const LIKE = 0.35; // Below this the two texts share too little for marks to help.

/** Words, numbers with their unit, and single signs. Text between ~~ is struck out. */
function pieces(text) {
  return text.split(/~~(.*?)~~/s).flatMap((part, i) =>
    (part.match(/\s+|[\p{L}\p{N}_.%]+|./gsu) || []).map((word) => ({
      word,
      struck: i % 2 === 1,
      key: (/\s/.test(word) ? ' ' : word) + (i % 2 ? '~' : ''),
      blank: /^\s+$/.test(word),
    })),
  );
}
/** Both texts in pieces, with the ones that the other side does not have marked. */
export function difference(before, after) {
  const a = pieces(before);
  const b = pieces(after);
  if (!before || !after || a.length > LIMIT || b.length > LIMIT) return [a, b];
  const best = Array.from({ length: a.length + 1 }, () => new Uint16Array(b.length + 1));
  for (let i = a.length - 1; i >= 0; i--)
    for (let j = b.length - 1; j >= 0; j--)
      best[i][j] =
        a[i].key === b[j].key ? best[i + 1][j + 1] + 1 : Math.max(best[i + 1][j], best[i][j + 1]);
  if (best[0][0] < LIKE * Math.min(a.length, b.length)) return [a, b];
  let i = 0;
  let j = 0;
  while (i < a.length || j < b.length) {
    if (i < a.length && j < b.length && a[i].key === b[j].key) {
      i++;
      j++;
    } else if (j >= b.length || (i < a.length && best[i + 1][j] >= best[i][j + 1])) a[i++].fresh = true;
    else b[j++].fresh = true;
  }
  return [a, b];
}
/** Neighbouring pieces with the same look become one, so that a changed phrase reads as one mark. */
export function joined(list) {
  const out = [];
  list.forEach((p, i) => {
    const fresh = Boolean(p.fresh && (!p.blank || (list[i - 1]?.fresh && list[i + 1]?.fresh)));
    const last = out.at(-1);
    if (last && last.fresh === fresh && last.struck === p.struck) last.word += p.word;
    else out.push({ word: p.word, fresh, struck: p.struck });
  });
  return out;
}
