// app.js — frontend de QS Studio. Sin librerías. El formulario de variables se dibuja con el esquema que entrega el
// backend (app/variables.py), así frontend y backend usan exactamente las mismas variables.
"use strict";
const $ = (s) => document.querySelector(s);
const ESTADO = { esquema: [], validado: null };

// ------------------------------------------------------------------------------------------------ utilidades
function log(texto, clase = "") {
  const d = document.createElement("div");
  d.className = clase;
  d.textContent = `${new Date().toLocaleTimeString()}  ${texto}`;
  $("#bitacora").prepend(d);
}

async function api(ruta, cuerpo = {}, ocupado = "") {
  if (ocupado) { $("#ocupado-texto").textContent = ocupado; $("#ocupado").hidden = false; }
  try {
    const r = await fetch(ruta, {
      method: "POST", headers: { "Content-Type": "application/json", "X-Token": window.QS_TOKEN },
      body: JSON.stringify(cuerpo),
    });
    const j = await r.json();
    (j.mensajes || []).forEach((m) => log(m));
    if (!j.ok) throw new Error(j.error || "Error desconocido");
    return j.resultado;
  } catch (e) {
    log(e.message, "error");
    throw e;
  } finally {
    $("#ocupado").hidden = true;
  }
}

function el(etiqueta, attrs = {}, ...hijos) {
  const n = document.createElement(etiqueta);
  for (const [k, v] of Object.entries(attrs)) {
    if (k === "class") n.className = v; else if (k.startsWith("on")) n.addEventListener(k.slice(2), v); else n.setAttribute(k, v);
  }
  hijos.flat().forEach((h) => n.append(h instanceof Node ? h : document.createTextNode(h ?? "")));
  return n;
}

function descargar(nombre, texto) {
  const a = el("a", { href: URL.createObjectURL(new Blob([texto], { type: "application/json" })), download: nombre });
  a.click();
  URL.revokeObjectURL(a.href);
}

function confirmar(titulo, texto) {
  const id = variables().recurso_id || "";
  const clave = id.slice(0, 8);
  $("#c-titulo").textContent = titulo;
  $("#c-texto").textContent = texto;
  $("#c-clave").textContent = clave;
  $("#c-entrada").value = "";
  $("#c-si").disabled = true;
  $("#c-entrada").oninput = () => { $("#c-si").disabled = $("#c-entrada").value.trim() !== clave; };
  return new Promise((ok) => {
    $("#confirmar").onclose = () => ok($("#confirmar").returnValue === "si");
    $("#confirmar").showModal();
    $("#c-entrada").focus();
  });
}

// ------------------------------------------------------------------------------------------------- variables
function dibujarVariables(esquema, valores, perfiles) {
  const f = $("#variables");
  f.innerHTML = "";
  for (const d of esquema) {
    let control;
    const v = valores[d.nombre];
    if (d.tipo === "opciones") {
      control = el("select", { name: d.nombre }, d.opciones.map(([val, txt]) => el("option", { value: val }, txt)));
      control.value = v;
    } else if (d.tipo === "si_no") {
      control = el("select", { name: d.nombre }, el("option", { value: "si" }, "Sí"), el("option", { value: "no" }, "No"));
      control.value = v ? "si" : "no";
    } else if (d.tipo === "lista") {
      control = el("input", { name: d.nombre, list: "dl-" + d.nombre, placeholder: perfiles.length ? "elige o escribe" : "sin perfiles: «Pegar credenciales»" });
      control.value = v ?? "";
      f.append(el("datalist", { id: "dl-" + d.nombre }, perfiles.map((p) => el("option", { value: p }))));
    } else {
      control = el("input", { name: d.nombre, type: d.tipo === "numero" ? "number" : "text" });
      control.value = v ?? "";
      if (d.patron) control.pattern = d.patron;
    }
    control.addEventListener("change", () => { ESTADO.validado = null; actualizarEnviar(); });
    f.append(el("label", { class: "campo" + (d.obligatoria ? " obligatoria" : "") }, el("span", {}, d.etiqueta), control, el("small", {}, d.ayuda)));
  }
}

function variables() {
  const out = {};
  for (const d of ESTADO.esquema) {
    const c = $(`#variables [name="${d.nombre}"]`);
    out[d.nombre] = d.tipo === "si_no" ? c.value === "si" : c.value.trim();
  }
  return out;
}

async function cargarVariables() {
  const r = await api("/api/variables");
  ESTADO.esquema = r.esquema;
  dibujarVariables(r.esquema, r.valores, r.perfiles);
  if (r.credenciales_en_memoria) mostrarIdentidad(r.credenciales_en_memoria, "en memoria");
}

function mostrarIdentidad(i, extra = "") {
  const rol = (i.arn || "").split("/")[1] || i.arn;
  $("#identidad").textContent = `cuenta ${i.cuenta} · ${rol}${extra ? " · " + extra : ""}`;
  $("#identidad").className = "identidad ok";
}

// -------------------------------------------------------------------------------------------------- acciones
$("#b-guardar").onclick = async () => {
  const r = await api("/api/guardar", { variables: variables() });
  r.errores.length ? log("Guardadas, pero revisa: " + r.errores.join(" · "), "error") : log("Variables guardadas.", "ok");
};

$("#b-probar").onclick = async () => {
  const r = await api("/api/probar", { variables: variables() }, "Probando conexión…");
  mostrarIdentidad(r);
  const c = $('#variables [name="cuenta"]');
  if (!c.value) c.value = r.cuenta;
  const x = r.recurso;
  x.error ? log("Conexión correcta, pero el recurso: " + x.error, "error")
    : log(`Conexión correcta. Recurso «${x.nombre}» · ${x.estado}${x.version_publicada ? " · versión publicada " + x.version_publicada : ""}${r.protegido ? " · PROTEGIDO (solo lectura)" : ""}`, "ok");
};

$("#b-credenciales").onclick = () => { $("#panel-credenciales").hidden = !$("#panel-credenciales").hidden; $("#cred-texto").focus(); };

$("#b-cred-verificar").onclick = async () => {
  const r = await api("/api/credenciales", { texto: $("#cred-texto").value, perfil: $("#cred-perfil").value, variables: variables() }, "Verificando credenciales…");
  $("#cred-texto").value = "";
  if (r.perfil) {
    log(`Perfil «${r.perfil}» guardado (${r.guardado_en.join(", ")}).`, "ok");
    await cargarVariables();
    mostrarIdentidad(r, "perfil " + r.perfil);
  } else {
    log("Credenciales verificadas; se usan solo en memoria mientras QS Studio siga abierto.", "ok");
    mostrarIdentidad(r, "en memoria");
    const c = $('#variables [name="cuenta"]');
    if (!c.value) c.value = r.cuenta;
  }
  $("#panel-credenciales").hidden = true;
};

$("#b-cred-olvidar").onclick = async () => {
  await api("/api/credenciales", { olvidar: true });
  $("#cred-texto").value = "";
  $("#identidad").textContent = "sin conexión verificada";
  $("#identidad").className = "identidad";
  log("Credenciales en memoria olvidadas.");
};

$("#b-buscar").onclick = async () => {
  const r = await api("/api/buscar", { variables: variables() }, "Listando paneles…");
  ESTADO.lista = r.lista;
  $("#panel-buscar").hidden = false;
  pintarLista("");
  log(`${r.lista.length} paneles encontrados.`);
};
$("#filtro-buscar").oninput = (e) => pintarLista(e.target.value.toLowerCase());

function pintarLista(q) {
  const caja = $("#lista-buscar");
  caja.innerHTML = "";
  ESTADO.lista.filter((x) => !q || (x.nombre || "").toLowerCase().includes(q) || x.id.includes(q)).slice(0, 300).forEach((x) =>
    caja.append(el("button", { type: "button", onclick: () => {
      $('#variables [name="recurso_id"]').value = x.id;
      $("#panel-buscar").hidden = true;
      log(`Elegido «${x.nombre}» (${x.id}).`);
      refrescarHistorial();
    } }, el("div", {}, x.nombre || "(sin nombre)"), el("small", {}, `${x.id} · ${String(x.actualizado).slice(0, 19)}`))));
}

$("#b-traer").onclick = async () => {
  const m = await api("/api/traer", { variables: variables() }, "Trayendo desde QuickSight…");
  const datos = [["Registro", m.registro], ["Nombre", m.nombre], ["Hojas", m.hojas], ["Visuales", m.visuales], ["Huella", m.huella],
    ["Versión publicada", m.version_publicada ?? "—"], ["Carpeta", m.ruta]];
  $("#r-traer").innerHTML = "";
  $("#r-traer").append(
    el("div", { class: "resultado" }, datos.map(([k, v]) => el("div", { class: "dato" }, el("b", {}, k), el("span", {}, String(v))))),
    el("div", { class: "acciones", style: "margin-top:12px" },
      el("button", { class: "sec", onclick: () => verArchivo(m.registro, "definicion.json", true) }, "Descargar definicion.json"),
      el("button", { class: "sec", onclick: () => usarEnEnviar(m.registro) }, "Cargar en «Validar y enviar»"),
      el("button", { class: "sec", onclick: () => verArchivo(m.registro, "resumen.md", false, "#r-traer-visor") }, "Ver resumen para el LLM")),
    el("pre", { id: "r-traer-visor", class: "informe", hidden: "" }));
  log(`Traído y registrado: ${m.ruta}`, "ok");
  refrescarHistorial();
};

async function verArchivo(registro, archivo, bajar, destino = "#visor") {
  const r = await api("/api/archivo", { variables: variables(), registro, archivo });
  if (bajar) return descargar(`${registro}_${archivo}`, r.texto);
  const v = $(destino);
  v.hidden = false;
  v.className = "informe";
  v.textContent = `${r.ruta}\n\n${r.texto}`;
  v.scrollIntoView({ behavior: "smooth", block: "nearest" });
}

async function usarEnEnviar(registro) {
  const r = await api("/api/archivo", { variables: variables(), registro, archivo: "definicion.json" });
  $("#json").value = r.texto;
  ESTADO.validado = null;
  actualizarEnviar();
  abrirPestana("enviar");
}

// ------------------------------------------------------------------------------------------- validar y enviar
function opcionesEnvio() {
  return { variables: variables(), texto: $("#json").value, hojas: $("#hojas").value, global: $("#global").checked,
    estricto: $("#estricto").checked, forzar: $("#forzar").checked, nota: $("#nota").value };
}
function firma() { const o = opcionesEnvio(); return JSON.stringify([o.texto, o.hojas, o.global, o.estricto, o.variables.tipo, o.variables.recurso_id]); }
function actualizarEnviar() { $("#b-enviar").disabled = ESTADO.validado !== firma(); }
["#json", "#hojas"].forEach((s) => $(s).addEventListener("input", () => { ESTADO.validado = null; actualizarEnviar(); }));
["#global", "#estricto"].forEach((s) => $(s).addEventListener("change", () => { ESTADO.validado = null; actualizarEnviar(); }));

function cargarArchivo(f) {
  if (!f) return;
  f.text().then((t) => { $("#json").value = t; ESTADO.validado = null; actualizarEnviar(); log(`Cargado ${f.name} (${(f.size / 1024).toFixed(0)} KB).`); });
}
$("#archivo").onchange = (e) => cargarArchivo(e.target.files[0]);
const zona = $("#zona");
zona.ondragover = (e) => { e.preventDefault(); zona.classList.add("encima"); };
zona.ondragleave = () => zona.classList.remove("encima");
zona.ondrop = (e) => { e.preventDefault(); zona.classList.remove("encima"); cargarArchivo(e.dataTransfer.files[0]); };

$("#b-validar").onclick = async () => {
  const r = await api("/api/validar", opcionesEnvio(), "Validando estructura…");
  const inf = $("#informe");
  inf.hidden = false;
  inf.textContent = r.informe;
  inf.className = "informe " + (r.apto ? "apto" : "noapto");
  ESTADO.validado = r.apto ? firma() : null;
  actualizarEnviar();
  log(r.apto ? "APTO para enviar." : `NO APTO: ${r.fallas ?? 1} problema(s).`, r.apto ? "ok" : "error");
};

$("#b-enviar").onclick = async () => {
  const v = variables();
  const ok = await confirmar("Enviar a QuickSight",
    `Se respalda lo vigente y se envía la propuesta al ${v.tipo === "tablero" ? "tablero" : "análisis"} ${v.recurso_id}` +
    (v.tipo === "tablero" ? (v.publicar ? " (se publica la versión nueva)." : " (se crea la versión sin publicar).") : "."));
  if (!ok) return log("Envío cancelado.");
  try {
    const m = await api("/api/enviar", { ...opcionesEnvio(), confirmado: true }, "Enviando y esperando a QuickSight…");
    log(`Envío exitoso · registro ${m.registro}${m.version_nueva ? " · versión " + m.version_nueva : ""}. Rollback disponible en «Historial».`, "ok");
    ESTADO.validado = null;
    actualizarEnviar();
  } finally {
    refrescarHistorial();
  }
};

// ---------------------------------------------------------------------------------------- historial y rollback
async function refrescarHistorial() {
  const v = variables();
  if (!v.recurso_id) return;
  let r;
  try { r = await api("/api/historial", { variables: v }); } catch { return; }
  $("#h-carpeta").textContent = `Carpeta: ${r.carpeta}` + (r.hay_base ? "" : " · aún sin línea base (usa «Traer»)");
  $("#b-rollback").disabled = !r.ultimo_envio;
  $("#b-rollback").title = r.ultimo_envio ? "Deshace " + r.ultimo_envio : "No hay envíos para deshacer";
  const tb = $("#tabla-historial tbody");
  tb.innerHTML = "";
  if (!r.historial.length) tb.append(el("tr", {}, el("td", { colspan: "7" }, "Sin registros para este ID.")));
  for (const m of r.historial) {
    const detalle = [m.nota, m.motivo, m.revierte && "revierte " + m.revierte, m.respaldo && "respaldo " + m.respaldo,
      m.version_nueva && "versión " + m.version_nueva, m.version_publicada && "publicada " + m.version_publicada,
      m.revertido_por && "revertido por " + m.revertido_por].filter(Boolean).join(" · ");
    const botones = [
      el("button", { class: "mini sec", onclick: () => verArchivo(m.registro, "resumen.md") }, "Resumen"),
      el("button", { class: "mini sec", onclick: () => verArchivo(m.registro, "definicion.json", true) }, "JSON"),
      el("button", { class: "mini sec", onclick: () => comparar(m.registro) }, "Comparar"),
      el("button", { class: "mini sec", onclick: () => usarEnEnviar(m.registro) }, "Editar"),
    ];
    if (m.accion === "envio") botones.push(el("button", { class: "mini sec", onclick: () => verArchivo(m.registro, "validacion.txt") }, "Validación"));
    if (m.accion === "envio" && m.resultado === "exitoso" && !m.revertido_por)
      botones.push(el("button", { class: "mini peligro", onclick: () => rollback(m.registro) }, "Rollback"));
    if (m.accion !== "envio" || m.resultado === "exitoso")
      botones.push(el("button", { class: "mini peligro", onclick: () => restaurar(m.registro) }, "Restaurar"));
    tb.append(el("tr", { class: m.revertido_por ? "tachado" : "" },
      el("td", {}, m.fecha.replace("T", " ")), el("td", {}, el("span", { class: "chip " + m.accion }, m.accion)),
      el("td", {}, m.resultado ? el("span", { class: "chip " + m.resultado }, m.resultado) : "—"),
      el("td", {}, el("code", {}, m.huella)), el("td", {}, `${m.hojas} · ${m.visuales}`), el("td", {}, detalle || "—"),
      el("td", {}, el("div", { class: "acciones" }, botones))));
  }
}

async function comparar(registro) {
  const r = await api("/api/comparar", { variables: variables(), a: registro });
  const v = $("#visor");
  v.hidden = false;
  v.className = "informe";
  v.textContent = `${registro} frente a la línea base:\n\n` + r.lineas.join("\n");
}

async function rollback(registro = null) {
  const ok = await confirmar("Rollback", `Se deshace ${registro ? "el envío " + registro : "el último envío"} y se deja la versión que estaba antes. Lo vigente se respalda primero.`);
  if (!ok) return log("Rollback cancelado.");
  try {
    const m = await api("/api/rollback", { variables: variables(), registro, confirmado: true }, "Revirtiendo…");
    log(`Rollback hecho · registro ${m.registro}.`, "ok");
  } finally { refrescarHistorial(); }
}
$("#b-rollback").onclick = () => rollback();

async function restaurar(registro) {
  const ok = await confirmar("Restaurar", `Se vuelve a enviar la definición de ${registro} (pasa por el validador; lo vigente se respalda primero).`);
  if (!ok) return log("Restauración cancelada.");
  try {
    const m = await api("/api/restaurar", { variables: variables(), registro, confirmado: true }, "Restaurando…");
    log(`Restaurado · registro ${m.registro}.`, "ok");
  } finally { refrescarHistorial(); }
}
$("#b-refrescar").onclick = refrescarHistorial;

// --------------------------------------------------------------------------------------------------- pestañas
function abrirPestana(nombre) {
  document.querySelectorAll(".pestanas button").forEach((b) => b.classList.toggle("activa", b.dataset.pestana === nombre));
  document.querySelectorAll(".pestana").forEach((p) => { p.hidden = p.id !== "p-" + nombre; });
  if (nombre === "historial") refrescarHistorial();
}
document.querySelectorAll(".pestanas button").forEach((b) => { b.onclick = () => abrirPestana(b.dataset.pestana); });

cargarVariables().then(() => {
  log("Listo. Revisa las variables de arriba y usa «Probar conexión».");
  const p = location.hash.slice(1);                    // #traer · #enviar · #historial abre esa pestaña
  if (["traer", "enviar", "historial"].includes(p)) abrirPestana(p);
});
