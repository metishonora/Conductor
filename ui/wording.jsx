import React from 'react';
import { difference, joined } from './difference.js';

/** Text that keeps its strikethrough. */
export const Marked = ({ text }) =>
  text.split(/~~(.*?)~~/s).map((part, i) => (i % 2 ? <s key={i}>{part}</s> : part));

/** The old and the new wording, with only the words that differ standing out. */
export function Wording({ before, after, struck }) {
  if (struck)
    return (
      <p className="struck">
        <s>{before.replaceAll('~~', '')}</s>
      </p>
    );
  const [was, now] = difference(before, after).map((list) =>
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
