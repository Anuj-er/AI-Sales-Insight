/* eslint-disable @typescript-eslint/no-require-imports */
const { test } = require("node:test");
const assert = require("node:assert/strict");
const { renderToStaticMarkup } = require("react-dom/server");
const { reportNarrative } = require("../.next/test-build/narrative");

test("the dashboard keeps narrative formatting and discards unrecognized elements and attributes", t => {
  const text = textContent => ({ nodeType: 3, textContent });
  const element = (localName, ...childNodes) => ({ nodeType: 1, localName, childNodes, id: "fixture" });
  const body = element("div", element("h3", text("Regional sales")),
    element("ul", element("li", element("strong", text("South")), text(" leads."))),
    element("table", element("tbody", element("tr", element("td", text("$766,611"))))),
    element("aside", text("Excluded")));
  const previousNode = globalThis.Node;
  const previousDocument = globalThis.document;
  t.after(() => {
    if (previousNode === undefined) delete globalThis.Node; else globalThis.Node = previousNode;
    if (previousDocument === undefined) delete globalThis.document; else globalThis.document = previousDocument;
  });
  globalThis.Node = { TEXT_NODE: 3, ELEMENT_NODE: 1 };
  globalThis.document = { createElement(tag) {
    assert.equal(tag, "template");
    return { content: { querySelector(selector) {
      assert.equal(selector, ".email-body");
      return { ...body, textContent: "Regional sales" };
    } } };
  } };
  assert.equal(reportNarrative(), null);
  assert.equal(renderToStaticMarkup(reportNarrative("<html></html>")),
    "<h4>Regional sales</h4><ul><li><strong>South</strong> leads.</li></ul><table><tbody><tr><td>$766,611</td></tr></tbody></table>");
});
