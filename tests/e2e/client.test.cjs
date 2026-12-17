// Exercise the actual browser script against a minimal DOM and deterministic timers.
const test = require("node:test");
const assert = require("node:assert/strict");
const vm = require("node:vm");
const fs = require("node:fs");
function harness() {
  const timers = [];
  const nodes = new Map();
  const elements = [];
  const make = tag => {
    const node = {
      tag, children: [], append(...items) {this.children.push(...items);},
      addEventListener(event, callback) {this[event] = callback;},
      setAttribute() {}, removeAttribute() {}, querySelector: () => ({focus() {}}),
      scrollIntoView() {},
    };
    elements.push(node);
    return node;
  };
  const ctx = {
    document: {
      getElementById(id) {if (!nodes.has(id)) nodes.set(id, make(id)); return nodes.get(id);},
      createElement: make, createTextNode: text => ({text}),
      querySelector: () => make("a"), querySelectorAll: () => [],
    },
    location: {}, window: {addEventListener() {}}, fetch: async () => {throw Error("offline");},
    setTimeout: fn => timers.push(fn), clearTimeout() {},
  };
  vm.runInNewContext(fs.readFileSync("web/app.js", "utf8"), ctx);
  return {ctx, nodes, timers, elements};
}
test("a bold citation opens its own source and escaped references stay literal", () => {
  const {ctx, elements} = harness();
  ctx.renderAnswer({answer_md:"**fact [1]** \\[1] [1](url)",sources:[{id:1,doc_title:"manual"}]});
  const links = elements.filter(el => el.className === "citation");
  assert.equal(links.length, 1);
  assert.ok(elements.find(el => el.tag === "strong").children.includes(links[0]));
  links[0].click({preventDefault() {}});
  assert.ok(elements.find(el => el.tag === "details").open);
});
test("polling resumes after transient failure without repeating the submission", async () => {
  const {ctx, nodes, timers} = harness();
  const run = {id:"job",total:1,processed:0,errors:0,status:"running"};
  ctx.handleRun(run);
  await timers.shift()();
  assert.ok(nodes.get("evaluation-start").disabled);
  ctx.fetch = async () => ({ok:true,json:async () => ({...run,status:"completed",processed:1})});
  await timers.shift()();
  assert.equal(nodes.get("evaluation-download").href, "/api/evaluations/job/results");
  assert.equal(nodes.get("evaluation-error").textContent, "");
});
