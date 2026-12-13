// 모델이 쓴 마크다운을 그린다. 제목·문단·목록·체크 목록·인용·구분선·코드 블록·표와 굵게·기울임·코드만 다룬다.
// HTML은 그리지 않고 글자 그대로 보인다. 링크는 주소를 열지 않고 글로만, 이미지는 대체 글로만 보인다.

import { Fragment, type ReactNode } from "react";

type Block =
  | { kind: "heading"; level: number; text: string }
  | { kind: "paragraph"; text: string }
  | { kind: "list"; ordered: boolean; items: ListItem[] }
  | { kind: "quote"; blocks: Block[] }
  | { kind: "code"; text: string }
  | { kind: "table"; head: string[]; rows: string[][] }
  | { kind: "rule" };

interface ListItem {
  text: string;
  checked: boolean | null;
  children: Block[];
}

const HEADING = /^(#{1,6})\s+(.*?)\s*#*\s*$/;
const FENCE = /^\s{0,3}(`{3,}|~{3,})/;
const RULE = /^\s{0,3}([-*_])(\s*\1){2,}\s*$/;
const ITEM = /^(\s*)([-*+]|\d{1,9}[.)])\s+(.*)$/;
const TABLE_SEP = /^\s*\|?\s*:?-{1,}:?\s*(\|\s*:?-{1,}:?\s*)*\|?\s*$/;
const MAX_DEPTH = 4;

/** 마크다운 글을 블록으로 나눈다(내보내는 것은 시험용). */
export function parseBlocks(source: string, depth = 0): Block[] {
  const lines = source.replace(/\r\n?/g, "\n").split("\n");
  const blocks: Block[] = [];
  let i = 0;
  while (i < lines.length) {
    const line = lines[i];
    if (!line.trim()) {
      i++;
      continue;
    }
    const fence = FENCE.exec(line);
    if (fence) {
      const marker = fence[1];
      const body: string[] = [];
      i++;
      while (i < lines.length && !lines[i].trimStart().startsWith(marker)) body.push(lines[i++]);
      i++;
      blocks.push({ kind: "code", text: body.join("\n") });
      continue;
    }
    const heading = HEADING.exec(line);
    if (heading) {
      blocks.push({ kind: "heading", level: heading[1].length, text: heading[2] });
      i++;
      continue;
    }
    if (RULE.test(line)) {
      blocks.push({ kind: "rule" });
      i++;
      continue;
    }
    if (line.trimStart().startsWith(">")) {
      const body: string[] = [];
      while (i < lines.length && lines[i].trimStart().startsWith(">")) body.push(lines[i++].trimStart().replace(/^>\s?/, ""));
      blocks.push(depth < MAX_DEPTH ? { kind: "quote", blocks: parseBlocks(body.join("\n"), depth + 1) } : { kind: "paragraph", text: body.join(" ") });
      continue;
    }
    if (line.includes("|") && i + 1 < lines.length && TABLE_SEP.test(lines[i + 1]) && lines[i + 1].includes("-")) {
      const head = cells(line);
      const rows: string[][] = [];
      i += 2;
      while (i < lines.length && lines[i].trim() && lines[i].includes("|")) rows.push(cells(lines[i++]));
      blocks.push({ kind: "table", head, rows });
      continue;
    }
    const item = ITEM.exec(line);
    if (item) {
      const [list, next] = parseList(lines, i, depth);
      blocks.push(list);
      i = next;
      continue;
    }
    const body: string[] = [];
    while (i < lines.length && lines[i].trim() && !startsBlock(lines, i)) body.push(lines[i++].trim());
    blocks.push({ kind: "paragraph", text: body.join(" ") });
  }
  return blocks;
}

function startsBlock(lines: string[], i: number): boolean {
  const line = lines[i];
  return (
    FENCE.test(line) ||
    HEADING.test(line) ||
    RULE.test(line) ||
    ITEM.test(line) ||
    line.trimStart().startsWith(">") ||
    (line.includes("|") && i + 1 < lines.length && TABLE_SEP.test(lines[i + 1]) && lines[i + 1].includes("-"))
  );
}

function parseList(lines: string[], start: number, depth: number): [Block, number] {
  const first = ITEM.exec(lines[start])!;
  const indent = first[1].length;
  const ordered = /\d/.test(first[2]);
  const items: ListItem[] = [];
  let i = start;
  while (i < lines.length) {
    const match = ITEM.exec(lines[i]);
    if (!match || match[1].length !== indent || /\d/.test(match[2]) !== ordered) break;
    const check = /^\[([ xX])\]\s+(.*)$/.exec(match[3]);
    const text: string[] = [check ? check[2] : match[3]];
    const nested: string[] = [];
    i++;
    while (i < lines.length) {
      const line = lines[i];
      const sub = ITEM.exec(line);
      if (!line.trim()) {
        if (i + 1 < lines.length && leading(lines[i + 1]) > indent) {
          nested.push("");
          i++;
          continue;
        }
        break;
      }
      if (leading(line) <= indent && (sub || startsBlock(lines, i))) break;
      if (leading(line) > indent && (sub || nested.length > 0)) nested.push(line.slice(Math.min(leading(line), indent + 2)));
      else if (nested.length > 0) nested.push(line.trim());
      else text.push(line.trim());
      i++;
    }
    items.push({
      text: text.join(" "),
      checked: check ? check[1] !== " " : null,
      children: nested.length > 0 && depth < MAX_DEPTH ? parseBlocks(nested.join("\n"), depth + 1) : [],
    });
    while (i < lines.length && !lines[i].trim() && i + 1 < lines.length && ITEM.exec(lines[i + 1])?.[1].length === indent) i++;
  }
  return [{ kind: "list", ordered, items }, i];
}

function leading(line: string): number {
  return line.length - line.trimStart().length;
}

function cells(line: string): string[] {
  const trimmed = line.trim().replace(/^\|/, "").replace(/\|$/, "");
  return trimmed.split("|").map((cell) => cell.trim());
}

const INLINE = /(`+)([^`]+?)\1|\*\*([^*]+?)\*\*|__([^_]+?)__|\*([^*\s][^*]*?)\*|!\[([^\]]*)\]\([^)]*\)|\[([^\]]+)\]\([^)]*\)/g;

/** 굵게·기울임·코드. 링크는 글만, 이미지는 대체 글만 남긴다. */
export function inline(text: string): ReactNode[] {
  const out: ReactNode[] = [];
  let last = 0;
  let key = 0;
  for (const match of text.matchAll(INLINE)) {
    const at = match.index ?? 0;
    if (at > last) out.push(text.slice(last, at));
    if (match[2] !== undefined) out.push(<code key={key++}>{match[2]}</code>);
    else if (match[3] !== undefined || match[4] !== undefined) out.push(<strong key={key++}>{match[3] ?? match[4]}</strong>);
    else if (match[5] !== undefined) out.push(<em key={key++}>{match[5]}</em>);
    else if (match[6] !== undefined) out.push(match[6] ? `[${match[6]}]` : "");
    else if (match[7] !== undefined) out.push(<span key={key++} className="md-link">{match[7]}</span>);
    last = at + match[0].length;
  }
  if (last < text.length) out.push(text.slice(last));
  return out;
}

function renderBlock(block: Block, key: number): ReactNode {
  switch (block.kind) {
    case "heading": {
      // 문서 안 제목은 화면 제목보다 낮게(#·## → h3, ### → h4 …)
      const Tag = (["h3", "h3", "h4", "h5", "h6", "h6"] as const)[block.level - 1];
      return <Tag key={key}>{inline(block.text)}</Tag>;
    }
    case "paragraph":
      return <p key={key}>{inline(block.text)}</p>;
    case "rule":
      return <hr key={key} />;
    case "code":
      return (
        <pre key={key} className="pre-block">
          {block.text}
        </pre>
      );
    case "quote":
      return <blockquote key={key}>{block.blocks.map(renderBlock)}</blockquote>;
    case "table":
      return (
        <div key={key} className="md-table">
          <table>
            <thead>
              <tr>
                {block.head.map((cell, j) => (
                  <th key={j}>{inline(cell)}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {block.rows.map((row, r) => (
                <tr key={r}>
                  {block.head.map((_, j) => (
                    <td key={j}>{inline(row[j] ?? "")}</td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      );
    case "list": {
      const items = block.items.map((item, j) => (
        <li key={j} className={item.checked === null ? undefined : "md-check"}>
          {item.checked !== null && <span aria-hidden="true">{item.checked ? "☑ " : "☐ "}</span>}
          {inline(item.text)}
          {item.children.length > 0 && <Fragment>{item.children.map(renderBlock)}</Fragment>}
        </li>
      ));
      return block.ordered ? <ol key={key}>{items}</ol> : <ul key={key}>{items}</ul>;
    }
  }
}

/** 마크다운 한 덩어리. 신뢰하지 않는 글이라 React 글자로만 그린다. */
export function Markdown({ text, testId }: { text: string; testId?: string }) {
  return (
    <div className="markdown" data-testid={testId}>
      {parseBlocks(text).map(renderBlock)}
    </div>
  );
}
