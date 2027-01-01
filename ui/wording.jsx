import React from 'react';
import { difference, joined } from './difference.js';

/** Text that keeps its strikethrough. */
export const Marked = ({ text }) =>
  text.split(/~~(.*?)~~/s).map((part, i) => (i % 2 ? <s key={i}>{part}</s> : part));

/** When a whole line stayed, lines are compared one by one, so that the new one stands out alone. */
function compared(before, after) {
  const [old, now] = [before.split('\n'), after.split('\n')];
  const whole = (line) => line.split('~~').length % 2 === 1;
  if (!old.some((x) => x.trim() && now.includes(x)) || ![...old, ...now].every(whole))
    return difference(before, after);
  const side = (lines, other, look) =>
    lines.flatMap((line, i) => {
      const words = other.includes(line) ? difference(line, line)[0] : look(line);
      if (!other.includes(line) && !words.some((p) => p.fresh)) words.forEach((p) => (p.fresh = true));
      return i ? [{ word: '\n', struck: false, blank: true }, ...words] : words;
    });
  return [
    side(old, now, (line) => difference(line, after)[0]),
    side(now, old, (line) => difference(before, line)[1]),
  ];
}

/** The old and the new wording, with only the words that differ standing out. */
export function Wording({ before, after, struck }) {
  if (struck)
    return (
      <p className="struck">
        <s>{before.replaceAll('~~', '')}</s>
      </p>
    );
  const [was, now] = compared(before, after).map((list) =>
    joined(list).map((p, i) => {
      const word = p.struck ? <s>{p.word}</s> : p.word;
      return p.fresh ? <mark key={i}>{word}</mark> : <React.Fragment key={i}>{word}</React.Fragment>;
    }),
  );
  return (
    <>
      {before && <del>{was}</del>}
      {after && <ins>{now}</ins>}
    </>
  );
}
