/** A fragment of an answer as a Markdown quote, with a blank line to write after it. */
export function quoteFragment(fragment: string): string {
  const lines = fragment.trim().split("\n");
  return `${lines.map((line) => `> ${line}`).join("\n")}\n\n`;
}
