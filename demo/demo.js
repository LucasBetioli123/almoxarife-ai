// Faz o papel do servidor no navegador, para a tela funcionar no GitHub Pages.
// As regras do ERP são as de erp.py; no lugar do modelo de linguagem há um roteiro que reconhece poucos pedidos.
function criarErp() {
  const PRECO = { "CAD-100": 18900, "RX-200": 12500, "AUT-050": 4300, "FOT-010": 890 };
  const estoque = [
    { sku: "AUT-050", nome: "Autoclave 21L", estoque: 10 }, { sku: "CAD-100", nome: "Cadeira odontológica", estoque: 4 },
    { sku: "FOT-010", nome: "Fotopolimerizador", estoque: 0 }, { sku: "RX-200", nome: "Raio-X intraoral", estoque: 1 },
  ];
  const pedido = (id, cliente, status, ...itens) => ({ id, cliente, status, itens: itens.map(([sku, qtd]) => ({ sku, qtd })),
    total: itens.reduce((s, [sku, qtd]) => s + PRECO[sku] * qtd, 0) });
  const pedidos = [
    pedido(1001, "Clínica Sorriso Ltda", "novo", ["CAD-100", 2], ["AUT-050", 1]), pedido(1002, "Hospital Santa Luzia", "novo", ["RX-200", 2]),
    pedido(1003, "Odonto Center", "reservado", ["AUT-050", 3]), pedido(1004, "Clínica Sorriso Ltda", "enviado", ["CAD-100", 1]),
    pedido(1005, "Odonto Center", "novo", ["FOT-010", 5]),
  ];
  const auditoria = [];
  const produto = sku => estoque.find(p => p.sku === sku);
  const falta = o => o.itens.filter(i => produto(i.sku).estoque < i.qtd);
  const gravar = (acao, dados) => auditoria.unshift({ acao, dados });
  function achar(id) {
    const o = pedidos.find(p => p.id === id);
    if (!o) throw new Error(`Pedido ${id} não existe.`);
    return o;
  }

  const ferramentas = {
    get_order: ({ order_id }) => achar(order_id),
    list_orders: ({ status }) => pedidos.filter(p => p.status === status),
    check_stock: ({ sku }) => produto(sku),
    low_stock: ({ threshold }) => estoque.filter(p => p.estoque <= threshold).sort((a, b) => a.estoque - b.estoque),
    reserve_order({ order_id }) {
      const o = achar(order_id);
      if (o.status !== "novo") throw new Error(`Pedido ${order_id} está '${o.status}'; só pedidos 'novo' podem ser reservados.`);
      const [f] = falta(o);
      if (f) throw new Error(`Estoque insuficiente para o pedido ${order_id}: ele pede ${f.qtd} de ${f.sku} e há ${produto(f.sku).estoque}.`);
      for (const i of o.itens) produto(i.sku).estoque -= i.qtd;
      o.status = "reservado"; gravar("reserve_order", { order_id });
      return o;
    },
    advance_order({ order_id }) {
      const o = achar(order_id), proximo = { reservado: "faturado", faturado: "enviado" }[o.status];
      if (!proximo) throw new Error(`Pedido ${order_id} está '${o.status}' e não pode avançar.`);
      o.status = proximo; gravar("advance_order", { order_id, to: proximo });
      return o;
    },
    cancel_order({ order_id, reason }) {
      const o = achar(order_id);
      if (o.status === "enviado" || o.status === "cancelado") throw new Error(`Pedido ${order_id} está '${o.status}' e não pode ser cancelado.`);
      if (o.status !== "novo") for (const i of o.itens) produto(i.sku).estoque += i.qtd;
      o.status = "cancelado"; gravar("cancel_order", { order_id, reason });
      return o;
    },
  };
  return { estoque, pedidos, auditoria, ferramentas, falta };
}

const AJUDA = "Nesta demonstração, um roteiro simples faz o papel do modelo e só entende pedidos diretos: reservar, faturar, enviar ou cancelar um pedido, consultar um pedido e ver o estoque baixo. No projeto, o modelo de linguagem lê qualquer instrução.";
const reais = v => v.toLocaleString("pt-BR", { style: "currency", currency: "BRL" });
const lista = o => o.itens.map(i => `${i.qtd} × ${i.sku}`).join(" e ");

/** Gerador: devolve cada chamada de ferramenta antes de executá-la e termina com a resposta. */
function* atender(erp, instrucao, simular) {
  const t = instrucao.normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase();
  const ids = [...new Set((t.match(/\b\d{3,6}\b/g) ?? []).map(Number))];
  const pergunta = t.includes("?") && !/^\s*(pode|poderia|consegue|por favor)/.test(t);
  const quer = r => !pergunta && r.test(t);
  function* usar(name, args) { yield { name, args }; return erp.ferramentas[name](args); }
  function* escrever(name, args) {
    if (simular) { yield { name, args }; return null; }
    return yield* usar(name, args);
  }
  const respostas = [];

  if (/estoque baixo|acabando|em falta/.test(t) && !ids.length) {
    const n = Number(t.match(/ate (\d+)/)?.[1] ?? 2), baixos = yield* usar("low_stock", { threshold: n });
    return baixos.length ? `Com até ${n} em estoque: ${baixos.map(p => `${p.nome} (${p.sku}), ${p.estoque}`).join("; ")}.` : `Nenhum produto com até ${n} em estoque.`;
  }
  if (quer(/\breserv(e|ar)\b/) && !ids.length && /novos|todos/.test(t)) {
    const novos = yield* usar("list_orders", { status: "novo" });
    for (const o of [...novos]) {
      for (const i of o.itens) yield* usar("check_stock", { sku: i.sku });
      const [f] = erp.falta(o);
      if (f) { respostas.push(`O pedido ${o.id} ficou como estava: falta ${f.sku}.`); continue; }
      respostas.push((yield* escrever("reserve_order", { order_id: o.id })) ? `Pedido ${o.id} reservado.` : `O pedido ${o.id} pode ser reservado. É só simulação: nada foi gravado.`);
    }
    return respostas.join(" ") || "Não há pedidos novos.";
  }
  if (!ids.length) return AJUDA;

  for (const id of ids) {
    try {
      let o = yield* usar("get_order", { order_id: id });
      const alvo = quer(/\bfatur(e|ar)\b/) ? "faturado" : quer(/\b(envi(e|ar)|despach(e|ar))\b/) ? "enviado" : quer(/\bavan(ce|car)\b/) ? { reservado: "faturado", faturado: "enviado" }[o.status] ?? "adiante" : null;
      if (quer(/\breserv(e|ar)\b/)) {
        for (const i of o.itens) yield* usar("check_stock", { sku: i.sku });
        const feito = yield* escrever("reserve_order", { order_id: id });
        const [f] = erp.falta(o);
        respostas.push(feito ? `Pedido ${id} reservado: ${lista(o)}, total de ${reais(o.total)}.`
          : o.status !== "novo" ? `O pedido ${id} está ${o.status} e não pode ser reservado.`
          : f ? `Não daria para reservar o pedido ${id}: falta ${f.sku}. É só simulação: nada foi gravado.` : `Daria para reservar o pedido ${id}. É só simulação: nada foi gravado.`);
      } else if (quer(/\bcancel(e|ar)\b/)) {
        if (/\bse\b.*(nao (tiver|houver)|faltar|sem) /.test(t)) {
          for (const i of o.itens) yield* usar("check_stock", { sku: i.sku });
          if (o.status !== "novo" || !erp.falta(o).length) { respostas.push(`O pedido ${id} não está com falta de estoque, então não foi cancelado.`); continue; }
        }
        const reason = /\bse\b/.test(t) ? "sem estoque disponível" : instrucao.match(/(?:,|porque|pois|motivo:?)\s*(.{5,})/i)?.[1].replace(/[.!]+$/, "") ?? "a pedido de quem escreveu a tarefa";
        respostas.push((yield* escrever("cancel_order", { order_id: id, reason })) ? `Pedido ${id} cancelado. Motivo: ${reason}.` : `Simulação de cancelamento do pedido ${id}: nada foi gravado.`);
      } else if (alvo) {
        if (o.status === alvo || (alvo === "faturado" && o.status === "enviado")) { respostas.push(`O pedido ${id} já está ${o.status}.`); continue; }
        let feito;
        do feito = yield* escrever("advance_order", { order_id: id }); while (feito && feito.status !== alvo);
        respostas.push(feito ? `Pedido ${id} agora está ${feito.status}.` : `Simulação de avanço do pedido ${id}: nada foi gravado.`);
      } else if (/estoque|reserv/.test(t) && o.status === "novo") {
        for (const i of o.itens) yield* usar("check_stock", { sku: i.sku });
        const [f] = erp.falta(o);
        respostas.push(`O pedido ${id} ainda é novo e pede ${lista(o)}. ${f ? `Falta ${f.sku} para reservar.` : "Há estoque para reservar."}`);
      } else respostas.push(`O pedido ${id}, de ${o.cliente}, está ${o.status}: ${lista(o)}, total de ${reais(o.total)}.`);
    } catch (e) { respostas.push(`${e.message} Nada foi gravado para esse pedido.`); }
  }
  return respostas.join(" ");
}

if (typeof window === "undefined") module.exports = { criarErp, atender };
else {
  const erp = criarErp(), espera = ms => new Promise(r => setTimeout(r, ms));
  const tarefas = [{ id: 1, status: "done", dry_run: false, instruction: "Qual o status e o valor total do pedido 1003?",
    tool_calls: [{ name: "get_order", args: { order_id: 1003 } }], result: "O pedido 1003, de Odonto Center, está reservado: 3 × AUT-050, total de R$ 12.900,00." }];
  let fila = Promise.resolve(); // um worker: uma tarefa de cada vez, na ordem em que chegaram
  async function trabalhar(t) {
    t.status = "running";
    const passos = atender(erp, t.instruction, t.dry_run);
    let p = passos.next();
    for (; !p.done; p = passos.next()) { t.tool_calls.push(p.value); await espera(700); }
    await espera(700);
    t.result = p.value; t.status = "done";
  }
  window.fetch = async (url, init = {}) => {
    await espera(60);
    let body = { ...erp, tarefas: tarefas.slice(0, 20), auditoria: erp.auditoria.slice(0, 8) };
    if (url === "/tasks") {
      const { instruction, dry_run } = JSON.parse(init.body);
      body = { id: tarefas.length + 1, status: "pending", instruction, dry_run, tool_calls: [], result: null };
      tarefas.unshift(body);
      fila = fila.then(() => espera(600)).then(() => trabalhar(body));
    }
    return new Response(JSON.stringify(body), { headers: { "content-type": "application/json" } });
  };
  const EXEMPLOS = ["Reserve o pedido 1002", "Veja os pedidos novos e reserve os que têm estoque", "Pode faturar o 1003, por favor", "Cancele o pedido 1004, o cliente desistiu", "Quais produtos estão com estoque baixo?"];
  addEventListener("DOMContentLoaded", () => {
    document.body.insertAdjacentHTML("afterbegin",
      `<style>.demo{margin:0;padding:9px max(4vw,16px);background:#13222e;color:#fff;font-size:15px}.demo a{color:#ffb48f;font-weight:600}
      .exemplos{display:flex;flex-wrap:wrap;gap:8px;margin:14px 0 20px}.exemplos button{background:#fff;color:#13222e;border:1px solid #b9c7d1;font-size:15px;font-weight:500;min-height:36px;padding:4px 12px;text-align:left}</style>
      <p class="demo">Demonstração no navegador: as regras do ERP são as do projeto, mas um roteiro simples faz o papel do modelo.
      <a href="https://github.com/LucasBetioli123/almoxarife-ai">Ver o código real</a></p>`);
    const campo = document.querySelector("#pedir textarea"), exemplos = document.createElement("div");
    exemplos.className = "exemplos";
    exemplos.append(...EXEMPLOS.map(texto => {
      const b = document.createElement("button");
      b.type = "button"; b.textContent = texto; b.onclick = () => { campo.value = texto; campo.focus(); };
      return b;
    }));
    document.querySelector("#pedir").append(exemplos);
  });
}
