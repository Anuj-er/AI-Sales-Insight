import { createElement, type ReactNode } from "react";

const formatting = new Set([
  "p", "br", "h1", "h2", "h3", "h4", "ul", "ol", "li", "strong", "em",
  "blockquote", "pre", "code", "table", "thead", "tbody", "tr", "td", "th", "hr",
]);

function renderNode(node: Node, key: number): ReactNode {
  if (node.nodeType === Node.TEXT_NODE) return node.textContent;
  if (node.nodeType !== Node.ELEMENT_NODE) return null;
  const tag = (node as Element).localName;
  if (!formatting.has(tag)) return null;
  if (tag === "br" || tag === "hr") return createElement(tag, { key });
  const children = Array.from(node.childNodes, renderNode);
  return createElement(/^h[1-4]$/.test(tag) ? "h4" : tag, { key }, children);
}

// Reuse the report's Markdown rendering. Copy only formatting and text into React.
export function reportNarrative(report?: string): ReactNode {
  if (!report) return null;
  const template = document.createElement("template");
  template.innerHTML = report;
  const narrative = template.content.querySelector(".email-body");
  return narrative?.textContent?.trim() ? Array.from(narrative.childNodes, renderNode) : null;
}
