import { Model } from "@partcad/react-prerendered";
import { useEffect, useState } from "react";
import { Link } from "react-router";

import assembly from "../../feature_interface/connect-mates.assy?raw";
import declarations from "../../feature_interface/partcad.yaml?raw";
import { excerpt } from "./excerpt";
import { DOCS, GITHUB, INSTALL, SOURCE } from "./links";
import content from "./partcad.json";

// The product this page is about: a motor mount, 'examples/feature_interface'.
const mount =
  content.children["/feature_interface"].assemblies["connect-mates"];

// What a part or an assembly can be made from, and an example of each.
const SOURCES = [
  ["CadQuery", "part", "/produce_part_cadquery_logo", "head_half"],
  ["build123d", "part", "/produce_part_subtractive", "bearing_block"],
  ["OpenSCAD", "part", "/produce_part_openscad", "cube"],
  ["A STEP file", "part", "/produce_part_step", "bolt"],
  ["A KiCad board", "part", "/produce_part_kicad", "Arduino_Nano"],
  ["A bent sheet", "part", "/produce_part_sheet_metal", "bracket"],
  ["A swept sketch", "part", "/produce_part_sweep", "pipe"],
  ["A building model", "part", "/produce_part_ifc", "structure"],
  ["A robot in URDF", "assembly", "/produce_assembly_urdf", "robot"],
  ["A DXF drawing", "part", "/produce_part_extrude", "dxf"],
];
const SECTIONS = { part: "parts", assembly: "assemblies" };

const COMMANDS = [
  ["pc render", "draws every part and assembly, from any angle"],
  ["pc qual test", "checks that they build, fit, and meet their requirements"],
  ["pc cae", "works out stress, vibration, heat and flow"],
  ["pc bom", "lists what to buy and what to make"],
  ["pc instructions", "writes the assembly instruction book"],
];

/** What `read` makes of the file at `url`; undefined until it is there. */
function useFile(url, read) {
  const [content, setContent] = useState();
  useEffect(() => {
    if (!url) return;
    const abort = new AbortController();
    fetch(url, { signal: abort.signal })
      .then((response) => {
        if (!response.ok) throw new Error(`HTTP ${response.status}`);
        return read(response);
      })
      .then(setContent)
      .catch((error) => {
        if (!abort.signal.aborted) console.error(`${url}: ${error.message}`);
      });
    return () => abort.abort();
  }, [url, read]);
  return content;
}

const json = (response) => response.json();
const text = (response) => response.text();

/** The bill of materials PartCAD worked out for the motor mount. */
function BillOfMaterials() {
  const details = useFile(`./${mount.data}`, json);
  if (!details) return <p>Loading the bill of materials…</p>;
  const items = details.bom?.items ?? [];
  if (!items.length) {
    return <p>This copy of the site was made without bills of materials.</p>;
  }
  return (
    <table>
      <thead>
        <tr>
          <th className="number">Count</th>
          <th>Item</th>
          <th>Vendor</th>
          <th>SKU</th>
        </tr>
      </thead>
      <tbody>
        {items.map((item) => (
          <tr key={item.name}>
            <td className="number">{item.count}</td>
            <td>{item.desc}</td>
            <td>{item.vendor}</td>
            <td>{item.sku}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

/**
 * An example package, and PartCAD's drawing of what is in it: put into the page
 * rather than an <img>, so that 'site.css' can set how thick its lines are.
 */
function Source({ label, kind, path, name }) {
  const row = content.children[path]?.[SECTIONS[kind]]?.[name];
  const isDrawing = row?.cover?.endsWith(".svg");
  const drawing = useFile(isDrawing && `./${row.cover}`, text);
  if (!row) return null;
  return (
    <li>
      <Link to={`/repository/${kind}${path}:${name}`}>
        <div
          className="drawing"
          aria-hidden
          dangerouslySetInnerHTML={{
            __html: drawing?.slice(drawing.indexOf("<svg")) ?? "",
          }}
        />
        {label}
      </Link>
    </li>
  );
}

export default function Home() {
  return (
    <main className="home">
      <section className="opening">
        <div className="claim">
          <h1>Hardware you can keep in Git</h1>
          <p>
            PartCAD describes a product that can be manufactured as text: its
            parts, how they fit together, where they come from and what they
            have to do. People, build servers and AI agents all work on the same
            files. It is free and open source.
          </p>
          <p className="actions">
            <Link to="/repository" className="main">
              Browse the examples
            </Link>
            <a href={INSTALL}>Install PartCAD</a>
          </p>
        </div>
        <div className="bench">
          <figure>
            <figcaption>connect-mates.assy</figcaption>
            <pre tabIndex={0}>{assembly}</pre>
          </figure>
          <figure>
            <figcaption>What PartCAD makes of it</figcaption>
            <div className="stage">
              <Model object={mount} assetsUrl="." theme="light" />
            </div>
          </figure>
        </div>
      </section>

      <section className="story">
        <h2>There are no coordinates in that file</h2>
        <div className="step">
          <div>
            <h3>An interface says how things fit</h3>
            <p>
              The holes of a NEMA 17 motor bracket are written down once, by
              name. Whatever has this interface goes onto whatever it mates
              with, so an assembly only has to say what connects to what.
            </p>
          </div>
          <pre tabIndex={0}>
            {excerpt(declarations, "nema-17-motor-bracket-3")}
          </pre>
        </div>
        <div className="step">
          <div>
            <h3>A part says where it comes from</h3>
            <p>
              A part is a CAD file or a script, and what is known about it: its
              interfaces, who sells it, or how it is made and out of what.
            </p>
          </div>
          <pre tabIndex={0}>
            {excerpt(declarations, "socket-head-m4-screw-6mm")}
          </pre>
        </div>
        <div className="step">
          <div>
            <h3>The bill of materials follows</h3>
            <p>
              Nobody keeps this list. PartCAD counts it from the assembly, so
              when the design changes, the list has already changed too.
            </p>
          </div>
          <div className="wide">
            <BillOfMaterials />
          </div>
        </div>
      </section>

      <section className="sources">
        <h2>Bring the CAD you already have</h2>
        <p>
          PartCAD is not a drawing tool. Each of these is an example package
          that starts from something else, and all of them can go into one
          product.
        </p>
        <ul>
          {SOURCES.map(([label, kind, path, name]) => (
            <Source key={label} {...{ label, kind, path, name }} />
          ))}
        </ul>
        <p>
          <a href={`${DOCS}supported.html`}>All supported formats</a>
        </p>
      </section>

      <section className="start">
        <div>
          <h2>Start a package</h2>
          <p>
            With Python installed, these three commands make a package in the
            current folder and check it. There is also an{" "}
            <a href={`${INSTALL}#partcad-ide`}>IDE</a> that needs nothing else.
          </p>
          <pre tabIndex={0}>
            {"pip install -U partcad\npc init\npc qual test"}
          </pre>
        </div>
        <div>
          <h2>Then ask it for things</h2>
          <dl>
            {COMMANDS.map(([command, what]) => (
              <div key={command}>
                <dt>{command}</dt>
                <dd>{what}</dd>
              </div>
            ))}
          </dl>
        </div>
      </section>

      <footer>
        <p>
          This website is a PartCAD example itself.{" "}
          <a href={SOURCE}>See how it is made</a>, or{" "}
          <a href={`${GITHUB}/issues`}>report a problem</a>.
        </p>
      </footer>
    </main>
  );
}
