#!/usr/bin/env node
import { readFileSync } from 'node:fs';
import { extname } from 'node:path';
import jsonc from 'jsonc-parser';

const [file, ...extra] = process.argv.slice(2);
if (!file || extra.length) {
  console.error('Usage: devenv-json-lint FILE');
  process.exit(2);
}

const source = readFileSync(file, 'utf8');
const withComments = extname(file).toLowerCase() === '.jsonc';
const errors = [];
jsonc.parseTree(source, errors, {
  allowTrailingComma: withComments,
  disallowComments: !withComments,
});
const lineStarts = [0];
for (const newline of source.matchAll(/\r\n|\n|\r/g)) {
  lineStarts.push(newline.index + newline[0].length);
}
const diagnostics = errors.slice(0, 20).map(({ error, offset }) => {
  let low = 0;
  let high = lineStarts.length;
  while (low + 1 < high) {
    const mid = (low + high) >>> 1;
    if (lineStarts[mid] <= offset) low = mid;
    else high = mid;
  }
  return { line: low + 1, message: jsonc.printParseErrorCode(error) };
});
console.log(JSON.stringify(diagnostics));
process.exitCode = errors.length ? 1 : 0;
