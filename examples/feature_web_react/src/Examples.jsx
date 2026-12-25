import { Repository } from "@partcad/react-prerendered/react-router";

import content from "./partcad.json";

/** Every package under 'examples/', the way the PartCAD IDE shows them. */
export default function Examples() {
  return (
    <main className="examples">
      <Repository
        content={content}
        basePath="/repository"
        assetsUrl="."
        theme="dark"
      />
    </main>
  );
}
