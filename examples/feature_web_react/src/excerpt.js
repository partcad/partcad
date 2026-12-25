/**
 * One declaration out of a YAML file: the line that is `<name>:`, and the lines
 * below it that are indented deeper. Its comments are left out.
 */
export function excerpt(yaml, name) {
  const lines = yaml.split("\n");
  const start = lines.findIndex((line) => line.trim() === `${name}:`);
  if (start === -1) throw new Error(`There is no '${name}:' in this file`);
  const indent = lines[start].search(/\S/);
  const length = lines
    .slice(start + 1)
    .findIndex((line) => line.trim() && line.search(/\S/) <= indent);
  return lines
    .slice(start, length === -1 ? undefined : start + 1 + length)
    .filter((line) => line.trim() && !line.trim().startsWith("#"))
    .map((line) => line.slice(indent).replace(/\s+#.*$/, ""))
    .join("\n");
}
