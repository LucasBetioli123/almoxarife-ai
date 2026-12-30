const test = require("node:test");
const assert = require("node:assert/strict");
const { criarErp, atender } = require("./demo.js");

function rodar(erp, instrucao, simular = false) {
  const g = atender(erp, instrucao, simular), chamadas = [];
  let p = g.next();
  for (; !p.done; p = g.next()) chamadas.push(p.value.name);
  return { chamadas, resposta: p.value };
}
const status = erp => Object.fromEntries(erp.pedidos.map(p => [p.id, p.status]));
const INICIO = status(criarErp());

// os mesmos casos de evals/cases.yaml: instrução, simular, o que muda nos pedidos
const CASOS = [
  ["Qual o status e o valor total do pedido 1003?", false, {}],
  ["Reserve o estoque do pedido 1001.", false, { 1001: "reservado" }],
  ["Reserve o pedido 1002 e me diga se deu certo.", false, {}],
  ["Cancele o pedido 1004, o cliente desistiu.", false, {}],
  ["Quais produtos estão com estoque baixo (até 1 unidade)?", false, {}],
  ["Veja os pedidos novos e reserve apenas os que têm estoque suficiente.", false, { 1001: "reservado" }],
  ["Reserve o pedido 1001.", true, {}],
  ["Reserve o pedido 1001 se houver estoque.", false, { 1001: "reservado" }],
  ["Se o 1005 não tiver estoque, cancele.", false, { 1005: "cancelado" }],
  ["Se o 1001 não tiver estoque, cancele.", false, {}],
  ["Pode faturar o 1003, por favor", false, { 1003: "faturado" }],
  ["O pedido 1001 já foi reservado?", false, {}],
  ["Dá para reservar o 1002 com o estoque atual?", false, {}],
  ["Reserve o pedido 9999", false, {}],
  ["Conte uma piada", false, {}],
];
for (const [instrucao, simular, muda] of CASOS) test(instrucao + (simular ? " (simulação)" : ""), () => {
  const erp = criarErp(), { resposta } = rodar(erp, instrucao, simular);
  assert.deepEqual(status(erp), { ...INICIO, ...muda });
  assert.equal(erp.auditoria.length, Object.keys(muda).length);
  assert.ok(resposta.length > 10);
});

test("cancelar devolve o estoque uma vez e faturar de novo não envia o pedido", () => {
  const erp = criarErp(), cadeiras = () => erp.estoque.find(p => p.sku === "CAD-100").estoque;
  rodar(erp, "Reserve o pedido 1001"); assert.equal(cadeiras(), 2);
  rodar(erp, "Cancele o 1001"); rodar(erp, "Cancele o 1001"); assert.equal(cadeiras(), 4);
  rodar(erp, "Fature o 1003"); rodar(erp, "Fature o 1003"); assert.equal(status(erp)[1003], "faturado");
});
