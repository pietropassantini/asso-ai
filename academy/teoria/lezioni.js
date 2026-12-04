/* SPDX-License-Identifier: MIT */
"use strict";

const byId = (id) => document.getElementById(id);
const number = new Intl.NumberFormat("it-IT", { maximumFractionDigits: 6 });
const compact = new Intl.NumberFormat("it-IT", { maximumFractionDigits: 3 });
const percent = new Intl.NumberFormat("it-IT", { style: "percent", maximumFractionDigits: 1 });
const showNumber = (id, value) => { byId(id).textContent = number.format(value); };

function status(id, text, error = false) {
  const panel = byId(id);
  panel.textContent = text;
  panel.dataset.state = error ? "error" : "ok";
}

function renderRows(id, rows, highlight = -1) {
  const body = byId(id);
  body.replaceChildren(...rows.map(([name, ...values], index) => {
    const row = document.createElement("tr");
    row.classList.toggle("winner", index === highlight);
    const heading = document.createElement("th");
    heading.scope = "row";
    heading.textContent = name;
    row.append(heading);
    values.forEach((value, i) => {
      const cell = document.createElement("td");
      cell.textContent = value;
      cell.classList.toggle("numeric", i === values.length - 1);
      row.append(cell);
    });
    return row;
  }));
}

function maximumIndex(values) {
  return values.reduce((best, value, index) => value > values[best] ? index : best, 0);
}

function initDecision() {
  const scenario = byId("scenario");
  const perspective = byId("vista");
  const seed = byId("seed");
  const form = byId("scegli");
  const candidates = () => ["A", "B", "C"].slice(0, Number(scenario.value));

  function renderInput() {
    const ownView = perspective.value === "posto";
    status("campi", ownView
      ? "Mano propria · tavolo · punteggi pubblici · mosse legali."
      : "Tutte le mani · tavolo · punteggi pubblici · stato della partita. L’agente riceve la vista per posto.");
    const tiles = candidates().map((id) => {
      const tile = document.createElement("span");
      tile.className = "tile";
      tile.textContent = id;
      return tile;
    });
    byId("candidati").replaceChildren(...tiles);
    form.hidden = !ownView;
    status("decisione-risultato", "");
    if (ownView && tiles.length === 0) {
      status("decisione-risultato", "La vista non contiene candidati.");
    }
  }

  [scenario, perspective].forEach((input) => input.addEventListener("change", renderInput));
  seed.addEventListener("input", () => status("decisione-risultato", ""));
  form.addEventListener("submit", (event) => {
    event.preventDefault();
    const available = candidates();
    if (available.length === 0) {
      status("decisione-risultato", "Scelta rifiutata. Nessun id legale.", true);
      return;
    }
    // A small deterministic stream, with rejection to keep the mapping uniform.
    const range = 2 ** 32;
    const limit = range - range % available.length;
    let draw = Number(seed.value);
    do {
      draw = (Math.imul(1664525, draw) + 1013904223) >>> 0;
    } while (draw >= limit);
    const chosen = available[draw % available.length];
    status("decisione-risultato", `Id scelto: ${chosen}. Probabilità per id: 1/${available.length}.`);
  });
  renderInput();
}

function initScoring() {
  const capture = byId("presa");
  const sweep = byId("scopa");
  const ids = ["A", "B", "C"];

  function render() {
    const weights = [Number(capture.value), Number(sweep.value)];
    showNumber("presa-val", weights[0]);
    showNumber("scopa-val", weights[1]);
    const scores = [weights[0], weights[0] + weights[1], 0];
    const winner = maximumIndex(scores);
    ids.forEach((id, i) => {
      const cell = byId(`score-${id.toLowerCase()}`);
      cell.textContent = number.format(scores[i]);
      cell.parentElement.classList.toggle("winner", i === winner);
    });
    const tied = ids.filter((_, i) => scores[i] === scores[winner]);
    const reason = tied.length > 1
      ? `Parità fra ${tied.join(", ")}. Vince ${ids[winner]} per ordine canonico.`
      : `${ids[winner]} ha lo score massimo (${number.format(scores[winner])}).`;
    status("scoring-risultato", reason);
  }

  [capture, sweep].forEach((input) => input.addEventListener("input", render));
  byId("pesi-reset").addEventListener("click", () => {
    capture.value = "2";
    sweep.value = "3";
    render();
  });
  render();
}

function initForward() {
  const inputs = { A: [1, 0], B: [1, 1], C: [0, 0] };
  const sets = { tutti: ["A", "B", "C"], solo: ["B"], inverso: ["C", "B", "A"] };
  const coefficient = byId("coeff");
  const batch = byId("batch");
  const vector = (items) => items.map((item) => number.format(item)).join("; ");

  function render() {
    const ids = sets[batch.value];
    const weight = Number(coefficient.value);
    showNumber("coeff-val", weight);
    const activations = ids.map((id) => {
      const preactivation = inputs[id].map((x) => x - 0.5);
      const hidden = preactivation.map((x) => Math.max(0, x));
      const score = 2 * hidden[0] + weight * hidden[1] - 1;
      return { preactivation, hidden, score };
    });
    // Display order can change, while ties still follow canonical A, B, C order.
    const bestScore = Math.max(...activations.map((row) => row.score));
    const chosen = ids.filter((_, i) => activations[i].score === bestScore).sort()[0];
    const winner = ids.indexOf(chosen);
    renderRows("forward-righe", ids.map((id, i) => {
      const { preactivation, hidden, score } = activations[i];
      return [id, vector(inputs[id]), vector(preactivation), vector(hidden), number.format(score)];
    }), winner);
    status("forward-risultato", `Forma uscita: [${ids.length}]. Id scelto: ${ids[winner]}.`);
  }

  batch.addEventListener("change", render);
  coefficient.addEventListener("input", render);
  render();
}

function initGradient() {
  const rate = byId("rate");
  const step = byId("passo");
  const loss = (weight) => (2 * weight - 4) ** 2;
  const gradient = (weight) => 4 * (2 * weight - 4);
  const epsilon = 0.01;
  let weight = 1.5;

  function render() {
    showNumber("peso", weight);
    showNumber("loss-train", loss(weight));
    showNumber("loss-val", (3 * weight - 5.4) ** 2);
    showNumber("derivata", gradient(weight));
    showNumber("differenza", (loss(weight + epsilon) - loss(weight - epsilon)) / (2 * epsilon));
  }

  rate.addEventListener("input", () => showNumber("rate-val", Number(rate.value)));
  step.addEventListener("click", () => {
    const before = weight;
    weight -= Number(rate.value) * gradient(weight);
    render();
    if (Math.abs(weight) > 10000) {
      step.disabled = true;
      status("passo-risultato", "Il peso è cresciuto oltre il campo della dimostrazione. Ripristina e riduci il learning rate.", true);
      return;
    }
    status("passo-risultato", `Peso: ${number.format(before)} → ${number.format(weight)}.`);
  });
  byId("peso-reset").addEventListener("click", () => {
    weight = 1.5;
    step.disabled = false;
    render();
    status("passo-risultato", "Peso ripristinato a 1,5.");
  });
  render();
}

function initImitation() {
  const turns = { due: ["A", "B"], tre: ["A", "B", "C"], una: ["A"] };
  const turn = byId("turno");
  const target = byId("target");
  const logit = byId("logit");

  function render() {
    const ids = turns[turn.value];
    Array.from(target.options).forEach((option) => {
      option.disabled = !ids.includes(option.value);
      option.hidden = option.disabled;
    });
    if (!ids.includes(target.value)) target.value = ids[0];
    const scores = [Number(logit.value), 0, -1].slice(0, ids.length);
    const largest = Math.max(...scores);
    const exponentials = scores.map((score) => Math.exp(score - largest));
    const sum = exponentials.reduce((total, x) => total + x, 0);
    const probabilities = exponentials.map((x) => x / sum);
    const loss = Math.log(sum) - (scores[ids.indexOf(target.value)] - largest);
    showNumber("logit-val", scores[0]);
    renderRows("probabilita", ids.map((id, i) => [id, number.format(scores[i]), percent.format(probabilities[i])]));
    status("loss-imitazione", `Loss sul target ${target.value}: ${compact.format(loss)}.`);
  }

  turn.addEventListener("change", render);
  target.addEventListener("change", render);
  logit.addEventListener("input", render);
  render();

  const split = byId("split-form");
  split.addEventListener("change", () => status("esito-split", ""));
  split.addEventListener("submit", (event) => {
    event.preventDefault();
    const deals = { train: new Set(), val: new Set() };
    split.querySelectorAll("select[data-deal]").forEach((field) => {
      deals[field.value].add(field.dataset.deal);
    });
    const shared = [...deals.train].filter((deal) => deals.val.has(deal));
    if (shared.length) {
      status("esito-split", `Sovrapposizione: ${shared.join(", ")} compare in entrambi i gruppi.`, true);
    } else if (deals.train.size === 0 || deals.val.size === 0) {
      status("esito-split", "Train e validation devono contenere almeno una distribuzione ciascuno.", true);
    } else {
      status("esito-split", `Distribuzioni disgiunte. Train: ${[...deals.train].join(", ")}. Validation: ${[...deals.val].join(", ")}.`);
    }
  });
}

document.querySelectorAll("form[data-quiz]").forEach((quiz) => {
  const feedback = quiz.querySelector("[data-feedback]");
  const explanation = quiz.querySelector("[data-explanation]");
  quiz.addEventListener("change", () => {
    feedback.textContent = "";
    explanation.hidden = true;
  });
  quiz.addEventListener("submit", (event) => {
    event.preventDefault();
    const answer = new FormData(quiz).get("scelta");
    const isCorrect = answer === quiz.dataset.correct;
    feedback.textContent = isCorrect ? "Risposta corretta." : "Riprova dopo aver osservato il simulatore.";
    feedback.dataset.state = isCorrect ? "ok" : "error";
    explanation.hidden = !isCorrect;
  });
});

const lessons = [initDecision, initScoring, initForward, initGradient, initImitation];
lessons[Number(document.body.dataset.day) - 1]?.();
