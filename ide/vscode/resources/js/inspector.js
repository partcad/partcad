//@ts-check
//
// PartCAD, 2024
//
// Author: Roman Kuzmenko
// Created: 2024-12-28
//
// Licensed under Apache License, Version 2.0.
//


(function () {
  // @ts-expect-error
  const vscode = acquireVsCodeApi();

  /**
   * The value as text rather than as markup.
   *
   * A path, a description or a hash reaches this view from a package's
   * configuration, and a package can be somebody else's: the content security
   * policy above keeps injected markup from running, but nothing else keeps it
   * from wrecking the table it is put in.
   */
  function escapeHtml(value) {
    const div = document.createElement('div');
    div.textContent = value === undefined || value === null ? '' : String(value);
    return div.innerHTML;
  }

  /** The value as text inside an attribute's double quotes, which 'escapeHtml' leaves as they are. */
  function escapeAttribute(value) {
    return escapeHtml(value).replace(/"/g, '&quot;');
  }

  // The object the view is showing, and its kind, for an answer that arrives
  // after the user may have moved on to another one (see 'typeUnchanged').
  let shownObject = undefined;
  let shownKind = undefined;


  // Handle messages sent from the extension to the webview
  window.addEventListener('message', event => {
    const message = event.data; // The json data that the extension sent
    let config = {};
    if (message.type === 'package' || message.type === 'sketch' || message.type === 'interface' || message.type === 'part' || message.type === 'assembly' || message.type === 'scene' || message.type === 'software' || message.type === 'cmf') {
      // What the explorer sends has one; what the Digital Thread asks to show
      // by name ('PartcadViewer.showObject') has none, and is shown all the same.
      config = message.obj['config'] || {};
    }
    switch (message.type) {
      // 'pc ide state' asking what is on screen: the table's rows as text, and
      // what each parameter field holds now -- which may be a value typed and
      // not yet applied with Update.
      case 'state':
        {
          const properties = {};
          for (const row of document.querySelectorAll('table.inspector tr')) {
            const cells = row.querySelectorAll('td');
            if (cells.length !== 2) {
              continue;
            }
            const label = cells[0].textContent.trim().replace(/:$/, '');
            const field = cells[1].querySelector('input, select, textarea');
            if (field && field.classList.contains('param-input')) {
              continue;
            }
            properties[label] = field ? field.value : cells[1].textContent.trim();
          }
          const values = {};
          for (const field of document.querySelectorAll('.param-input')) {
            values[field.id] = field.value;
          }
          vscode.postMessage({ action: 'state', token: message.token, properties, values });
          return;
        }
      // An object's type picked from the list and nothing converted --
      // declined, refused or failed: the list goes back to the type the object
      // has. Only if that object is still the one shown; another one has a list
      // of its own.
      case 'typeUnchanged':
        {
          const select = document.getElementById('pc-type');
          if (select && shownObject && shownKind === message.kind && shownObject['pkg'] === message.pkg && shownObject['name'] === message.name) {
            // @ts-expect-error
            select.value = message.value;
            // @ts-expect-error
            select.disabled = false;
          }
          return;
        }
      case 'clear':
        shownObject = undefined;
        shownKind = undefined;
        let contents = document.querySelector('.contents');
        if (contents) {
          contents.innerHTML = 'Select the item in the Explorer view above to see details here.';
        }
        break;
      case 'package':
        {
          let contents = document.querySelector('.contents');
          if (contents) {
            let html = `<table class="inspector">`;
            html += `<tr><td>Name:</td><td>${message.obj['name']}</td></tr>`;
            html += `<tr><td>Parent:</td><td>${message.obj['pkg']}</td></tr>`;
            if ('desc' in config) {
              html += `<tr><td>Description:</td><td>${config['desc']}</td></tr>`;
            }
            html += `<tr><td>Type:</td><td>${config['type']}</td></tr>`;
            if (config['type'] === 'git' && 'importUrl' in config) {
              html += `<tr><td>Git:</td><td>${config['importUrl']}</td></tr>`;
            }
            html += `</table>`;
            contents.innerHTML = html;
          }
          break;
        }
      case 'software':
        {
          // Software is a file the package ships and not geometry, so this says
          // what the file is and where it is, and asks for no render: whatever
          // the Digital Thread is showing stays as it is.
          let contents = document.querySelector('.contents');
          if (contents) {
            let html = `<table class="inspector">`;
            html += `<tr><td>Name:</td><td>${escapeHtml(message.obj['name'])}</td></tr>`;
            html += `<tr><td>Package:</td><td>${escapeHtml(message.obj['pkg'])}</td></tr>`;
            html += `<tr><td>Type:</td><td>${escapeHtml(config['type'])}</td></tr>`;
            if ('desc' in config) {
              html += `<tr><td>Description:</td><td>${escapeHtml(config['desc'])}</td></tr>`;
            }
            // 'item_path' is where the file is on disk, which is what the user
            // needs; 'path' is the fallback for a package that declares one
            // without PartCAD having resolved it.
            const filePath = config['item_path'] || config['path'];
            if (filePath) {
              html += `<tr><td>Path:</td><td>${escapeHtml(filePath)}</td></tr>`;
            }
            // Absent for a file the package carries itself, where the revision
            // of the package is what identifies it and no hash is required.
            if (config['fileHash']) {
              html += `<tr><td>Hash:</td><td>${escapeHtml(config['fileHash'])}</td></tr>`;
            }
            html += `</table>`;
            contents.innerHTML = html;
          }
          break;
        }
      case 'cmf':
        {
          // A colour, a material or a finish: what an object is made in. There
          // is nothing to render and nothing to set, so this says what the
          // explorer row says of it, and the Digital Thread's CMF tab the rest.
          let contents = document.querySelector('.contents');
          if (contents) {
            const kinds = { color: 'Colour', material: 'Material', finish: 'Finish' };
            let html = `<table class="inspector">`;
            html += `<tr><td>Name:</td><td>${escapeHtml(message.obj['name'])}</td></tr>`;
            html += `<tr><td>Package:</td><td>${escapeHtml(message.obj['pkg'])}</td></tr>`;
            html += `<tr><td>Kind:</td><td>${escapeHtml(kinds[message.obj['kind']] || message.obj['kind'])}</td></tr>`;
            if (config['type'] === 'alias') {
              html += `<tr><td>Type:</td><td>alias</td></tr>`;
            }
            if (config['desc']) {
              html += `<tr><td>Description:</td><td>${escapeHtml(config['desc'])}</td></tr>`;
            }
            if (config['display']) {
              html += `<tr><td>Display:</td><td>${escapeHtml(config['display'])}</td></tr>`;
            }
            if (config['manufacturable'] !== undefined) {
              html += `<tr><td>Manufacturable:</td><td>${config['manufacturable'] ? 'yes' : 'no (display only)'}</td></tr>`;
            }
            html += `</table>`;
            contents.innerHTML = html;
          }
          break;
        }
      case 'sketch':
      case 'interface':
      case 'part':
      case 'assembly':
      // A scene is shown exactly as an assembly is: it takes parameters the
      // same way, and it is inspected in the viewer the same way.
      case 'scene':
        {
          let contents = document.querySelector('.contents');
          let html = '';
          if (contents) {
            let inspectorParams = {};
            html += `<table class="inspector">`;
            html += `<tr><td>Name:</td><td>${message.obj['name']}</td></tr>`;
            html += `<tr><td>Package:</td><td>${message.obj['pkg']}</td></tr>`;
            // if ('desc' in config) {
            //   html += `<tr><td>Description:</td><td>${config['desc']}</td></tr>`;
            // }
            if (message.typeChange && message.typeChange.options) {
              // A list of the types the part, the sketch or the assembly can be
              // converted into, its own selected. Picking another one asks, and
              // converts, in the extension: the options and the reason one is
              // not offered are decided there (see 'conversions.ts').
              html += `<tr><td>Type:</td><td>`;
              html += `<select id="pc-type" class="type-select" name="type" title="Convert the ${message.type} into another type">`;
              for (const option of message.typeChange.options) {
                const selected = option === config['type'] ? ' selected' : '';
                html += `<option value="${escapeAttribute(option)}"${selected}>${escapeHtml(option)}</option>`;
              }
              html += `</select></td></tr>`;
            } else if (message.type !== 'interface') {
              const reason = message.typeChange && message.typeChange.reason;
              const title = reason ? ` title="${escapeAttribute(reason)}"` : '';
              html += `<tr><td>Type:</td><td${title}>${escapeHtml(config['type'])}</td></tr>`;
            }

            if (config["type"] && config["type"] === "alias") {
              html += `<tr><td>Target:</td><td>${config['target']}</td></tr>`;
              if ('package' in config) {
                html += `<tr><td>Target package:</td><td>${config['package']}</td></tr>`;
              }

            } else {
              html += `<tr><td>Description:</td><td>`;
              html += `<textarea id="desc" class="property-input" name="desc" readonly>`;
              html += `</textarea>`;
              html += `</td></tr>`;
            }


            if (config["parameters"]) {
              html += `<tr><td colspan=2>Parameters:</td></tr>`;
              for (const paramName in config["parameters"]) {
                const param = config["parameters"][paramName];
                if (param["type"] === "array") {
                  /* FIXME(clairbee): Not implemented in VS Code yet */
                  continue;
                }

                html += `<tr><td>${paramName}:</td><td>`;
                let value = '';
                // What the object was shown with first, and only then what it
                // declares: the default used to overwrite the value it was just
                // updated to, so after "Update" every field went back to its
                // default while the viewer showed the updated object.
                const applied = message.params && paramName in message.params;
                // The value the object is built with: the default, unless the
                // user's configuration or a reference gave it another.
                const current = "value" in param ? param["value"] : param["default"];
                if (applied) {
                  value = message.params[paramName];
                } else if ("value" in param || "default" in param) {
                  if (param["type"] === "float") {
                    let num = parseFloat(current);
                    if (Number.isInteger(num)) {
                      value = num.toFixed(1);
                    } else {
                      value = num.toString();
                    }
                  } else {
                    value = current;
                  }
                }
                if ("enum" in param || param["type"] === "bool") {
                  let options = [];
                  let classes = "param-input";
                  if (param["type"] === "bool") {
                    options = ["false", "true"];
                    value = value ? "true" : "false";
                    classes = "param-input pc-param-bool";
                  } else {
                    options = param["enum"];
                  }
                  html += `<select id="${paramName}" class="${classes}" name="${paramName}">`;
                  for (const i in options) {
                    html += `<option value="${options[i]}" `;
                    if (options[i] === value) {
                      html += "selected";
                    }
                    html += `>${options[i]}</option>`;
                  }
                  html += `</select>`;
                } else {
                  let inputType = 'text';
                  switch (param["type"]) {
                    case 'int':
                    case 'float':
                      break;
                    case 'string':
                  }
                  let extraAttributes = '';
                  if (param["type"] === "int") {
                    inputType = 'number';
                    if (value === '') {
                      value = "0";
                    }
                  } else if (param["type"] === "float") {
                    inputType = 'text';
                    if (value === '') {
                      value = "0.0";
                    }
                    // extraAttributes = 'step="any"';
                    extraAttributes = 'inputmode="decimal" pattern="[0-9]*[.,]?[0-9]*"';
                  }
                  html += `<input id="${paramName}" class="param-input" name="${paramName}" type="${inputType}" ${extraAttributes} value="${value}"/>`;
                }
                html += `</td></tr>`;
              }
              html += `<tr><td colspan=2><button class="update-button">Update</button></td></tr>`;
            }
            html += `</table>`;
            contents.innerHTML = html;
            shownObject = message.obj;
            shownKind = message.type;

            const typeSelect = document.getElementById('pc-type');
            if (typeSelect) {
              typeSelect.addEventListener('change', () => {
                // @ts-expect-error
                const to = typeSelect.value;
                if (to === config['type']) {
                  return;
                }
                // Until the extension says how it ended: converted, the view is
                // drawn again; not, it is put back ('typeUnchanged').
                // @ts-expect-error
                typeSelect.disabled = true;
                vscode.postMessage({ action: 'changeType', kind: message.type, obj: message.obj, to: to });
              });
            }

            const allInputs = contents.getElementsByClassName("param-input");
            for (let i = 0; i < allInputs.length; i++) {
              const item = allInputs[i];
              item.addEventListener('change', () => {
                // this works and produces false
                // if (contents) {
                //   contents.innerHTML = item.nodeValue ? item.nodeValue : "false";
                // }

                if ("pc-param-bool" in item.classList) {
                  // @ts-expect-error
                  inspectorParams[item.id] = item.value === "true";
                } else {
                  // @ts-expect-error
                  inspectorParams[item.id] = item.value;
                }
              });
            }

            const updateButton = contents.querySelector('.update-button');
            if (updateButton) {
              updateButton.addEventListener('click', () => {
                var command;
                if (message.type === 'sketch') {
                  command = "partcad.inspectSketch";
                } else if (message.type === 'assembly') {
                  command = "partcad.inspectAssembly";
                } else if (message.type === 'scene') {
                  command = "partcad.inspectScene";
                } else if (message.type === 'interface') {
                  command = "partcad.inspectInterface";
                } else {
                  command = "partcad.inspectPart";
                }
                vscode.postMessage({
                  action: 'command',
                  command: command,
                  params: [message.obj, inspectorParams],
                });
              });
            }

            if ('desc' in config) {
              let desc = document.getElementById('desc'); // as HTMLTextAreaElement;
              if (desc) {
                // @ts-expect-error
                desc.value = config["desc"];
              }
            }
          }
          break;
        }
    }
  });

}());
