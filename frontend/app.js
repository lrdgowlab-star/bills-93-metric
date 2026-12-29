"use strict";

const byId = (id) => document.getElementById(id);
const nav = [...document.querySelectorAll("[data-view]")];
const markets = { moneyline: "Moneyline", ats: "Against the Spread" };
const marketPills = { moneyline: "ML", ats: "ATS" };
const strategies = {
  buffalo_stampede: "Buffalo Stampede",
  all: "Pure Beef",
  great_wall_dog: "Great Wall Underdog",
  chemistry: "Trench Bullies",
};
const cohortLabels = { ...strategies, chemistry_dog: "Trench Bullies (DOG)", trench_bullies_fav: "Trench Bullies (FAV)", chemistry: "Trench Bullies (All)" };
const jetLagBonus = "Jet-Lag Bonus";
const contextLabels = { jet_lag: jetLagBonus, vet_line: "Vet Line" };
const strategyArt = {
  buffalo_stampede: '<path d="M7.4 10C4 9.8 2.5 7.4 2.2 4.2c1.8 2 3.4 2.5 6.4 2.5m8 3.3c3.4-.2 4.9-2.6 5.2-5.8-1.8 2-3.4 2.5-6.4 2.5" fill="var(--bills-red)"/><path d="m12 4.6 2.1 1.2L16.8 5l.5 2.7 3 2.4-3.2 1.7-.9 5.4-1.7 2.9-2.5 1.1-2.5-1.1-1.7-2.9-.9-5.4-3.2-1.7 3-2.4.5-2.7 2.7.8Z" fill="currentColor"/><path d="m8.5 11 1.7.8m5.3-.8-1.7.8m-4.2 5.3 2.4.6 2.4-.6" fill="none" stroke="var(--inset)" stroke-width="1.35" stroke-linecap="round"/>',
  great_wall_dog: '<path d="M3 7V3h4v3h3V3h4v3h3V3h4v10c0 4-4 7-9 9-5-2-9-5-9-9Z" fill="currentColor"/><path d="M3 9h18M4 14h16M8 9v5m8-5v5m-4 0v6" stroke="var(--inset)" stroke-width="1.6"/>',
  chemistry: '<path d="M5 7 2 3l1 8 2 2v4l4 4h6l4-4v-4l2-2 1-8-3 4-3-3H8Z" fill="currentColor"/><path d="m7 10 3 2m7-2-3 2m-6 3h8v3H8Zm3 0v3m2-3v3" fill="none" stroke="var(--inset)" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"/>',
  all: '<circle cx="12" cy="12" r="10" fill="currentColor"/><circle cx="12" cy="12" r="7.5" fill="none" stroke="var(--inset)" stroke-width="1.2"/><circle cx="12" cy="12" r="2" fill="var(--inset)"/><path d="M7 10v4m10-4v4" fill="none" stroke="var(--inset)" stroke-width="2" stroke-linecap="round"/>',
  jet_lag: '<path d="M21 3c1 1 0 3-1 4l-4 4 3 8-2 2-5-7-4 4v3l-2 1-2-4-4-2 1-2h3l4-4-7-5 2-2 8 3 4-4c2-2 4-1 6 1Z" fill="currentColor" transform="translate(1 1) scale(.92)"/><path d="m16 6 2 2" stroke="var(--inset)" stroke-width="1.5" stroke-linecap="round"/>',
  vet_line: '<path d="M12 2 3 5v7c0 4 4 8 9 10 5-2 9-6 9-10V5Z" fill="currentColor"/><path d="m12 5 1 2.7h2.9l-2.3 1.8.8 2.8-2.4-1.7-2.4 1.7.8-2.8-2.3-1.8H11Z" fill="#E6B64D"/><path d="m7 13 5 3 5-3m-3.5 5L12 19l-1.5-1" fill="none" stroke="white" stroke-width="1.4" stroke-linecap="round" stroke-linejoin="round"/>',
};
const travelStrategies = {
  home: "Home team",
  line: "Home team + bigger O-Line",
  line_dog: "Home underdog + bigger O-Line",
  chemistry: "Home team + bigger O-Line + better chemistry",
  chemistry_dog: "Home underdog + bigger O-Line + better chemistry",
};
const rounds = { WC: "Wild Card", DIV: "Divisional", CON: "Conference Championships", SB: "Super Bowl" };
const teams = {
  ARI: "Cardinals", ATL: "Falcons", BAL: "Ravens", BUF: "Bills", CAR: "Panthers", CHI: "Bears",
  CIN: "Bengals", CLE: "Browns", DAL: "Cowboys", DEN: "Broncos", DET: "Lions", GB: "Packers",
  HOU: "Texans", IND: "Colts", JAX: "Jaguars", KC: "Chiefs", LA: "Rams", LAC: "Chargers",
  LV: "Raiders", MIA: "Dolphins", MIN: "Vikings", NE: "Patriots", NO: "Saints", NYG: "Giants",
  NYJ: "Jets", PHI: "Eagles", PIT: "Steelers", SEA: "Seahawks", SF: "49ers", TB: "Buccaneers",
  TEN: "Titans", WAS: "Commanders",
};
const dateFormat = new Intl.DateTimeFormat("en-US", {
  weekday: "short", month: "short", day: "numeric", timeZone: "UTC",
});

let seasons = [];
let view = "this-week";
let slate;
let staticHosting = false;
let bankroll;
let roiScenarios = [];
let travelBacktest;
let chemistryMax;
const variant = "size_and_injury";
const currency = new Intl.NumberFormat("en-US", { style: "currency", currency: "USD", signDisplay: "exceptZero" });

function escapeHtml(value) {
  return String(value).replace(/[&<>"']/g, (c) => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
  }[c]));
}

function decimal(value, digits = 1) {
  return Number.isFinite(value) ? value.toFixed(digits) : "—";
}

function sizing(line) {
  return line ? `${decimal(line.height_inches)}″ · ${decimal(line.weight_lbs)} lb` : "Size unavailable";
}

function pct(value, digits = 2) {
  return Number.isFinite(value) ? `${decimal(value, digits)}%` : "—";
}

function weekName(week) {
  return rounds[week.games[0]?.game_type] || `Week ${week.week}`;
}

function funds(cents) {
  return Number.isFinite(cents) ? currency.format(cents / 100) : "—";
}

function tone(cents) {
  return cents > 0 ? "result-good" : cents < 0 ? "result-bad" : "";
}

function record(stats) {
  return `${stats.wins}–${stats.losses}–${stats.pushes}`;
}

function statRow(label, stats, annual = false) {
  const seasonsWon = annual ? "" : ` · ${stats.profitable_seasons}/${stats.by_season.length} profitable seasons`;
  return `<div class="stat-row">
    <div><strong>${escapeHtml(label)}</strong><small>${stats.bets.toLocaleString()} bets · ${record(stats)} · ${pct(stats.win_pct)} wins${seasonsWon}</small></div>
    <div><strong class="${tone(stats.net_cents)}">${funds(stats.net_cents)}</strong><small>${pct(stats.roi_pct)} ROI</small></div>
  </div>`;
}

function renderTravel() {
  const cohort = travelBacktest[byId("travel-cohort").value];
  const market = byId("travel-market").value;
  byId("travel-list").innerHTML = Object.entries(travelStrategies).map(([key, label]) =>
    statRow(label, cohort[key][market])
  ).join("");
}

function strategyFamily(rule) {
  return rule === "chemistry_dog" || rule === "trench_bullies_fav" ? "chemistry" : rule;
}

function strategyIcon(rule) {
  return `<svg class="strategy-icon strategy-icon-${rule}" viewBox="0 0 24 24" aria-hidden="true">${strategyArt[rule]}</svg>`;
}

function rankRoiScenarios() {
  const labels = {
    buffalo_stampede: cohortLabels.buffalo_stampede,
    great_wall_no_chemistry: cohortLabels.great_wall_dog,
    chemistry_dog: cohortLabels.chemistry_dog,
    trench_bullies_fav: cohortLabels.trench_bullies_fav,
    all: cohortLabels.all,
  };
  const splits = { with_vet_line: "+ Vet Line", without_vet_line: "No Vet Line" };
  const rows = Object.entries(labels).flatMap(([rule, label]) =>
    Object.keys(markets).flatMap((market) => Object.entries(splits).flatMap(([key, split]) => {
      const stats = bankroll[rule]?.[market]?.[key];
      return stats ? [{ rule, label, market, key, split, stats }] : [];
    })));
  rows.filter(({ stats }) => stats.win_pct != null)
    .sort((a, b) => b.stats.win_pct - a.stats.win_pct)
    .forEach((row, index) => { row.winRank = index + 1; });
  rows.sort((a, b) => (b.stats.roi_pct ?? -Infinity) - (a.stats.roi_pct ?? -Infinity));
  return rows.map((row, index) => ({ ...row, rank: index + 1 }));
}

const playRoiCutoff = 11;

function roiTierClass(rank) {
  return rank <= 8 ? "roi-tier-prime" : rank <= playRoiCutoff ? "roi-tier-solid" : "roi-tier-lower";
}

function renderRoiChart() {
  byId("roi-chart-rows").innerHTML = roiScenarios.map(({ rank, label, market, split, stats }) => `
    <tr class="${roiTierClass(rank)}">
      <td>#${rank}</td>
      <th scope="row">${label}<small>${marketPills[market]} · ${split}</small></th>
      <td class="${tone(stats.roi_pct)}"><strong>${stats.roi_pct > 0 ? "+" : ""}${pct(stats.roi_pct)}</strong></td>
      <td>${pct(stats.win_pct)}</td>
      <td>${record(stats)}</td>
    </tr>`).join("") || '<tr><td colspan="5">ROI chart data is unavailable.</td></tr>';
}

function scenarioForBet(option, game) {
  if (game.home_young_oline_snap_share == null || game.away_young_oline_snap_share == null) return null;
  const rule = option.rule === "great_wall_dog" && !game.signals[option.market].buffalo_stampede
    ? "great_wall_no_chemistry" : option.rule;
  const key = game.vet_line_edge ? "with_vet_line" : "without_vet_line";
  const scenario = roiScenarios.find((row) => row.rule === rule && row.market === option.market && row.key === key);
  return scenario?.stats.roi_pct == null ? null : scenario;
}

function scenarioRankBadges(scenario) {
  if (!scenario) return "";
  const total = roiScenarios.length;
  return `<span class="slate-strategy-ranks">
    <span class="badge roi-rank-badge" title="Ranked #${scenario.rank} of ${total} scenarios by ${seasons.length}-yr ROI">ROI #${scenario.rank}/${total}</span>
    ${scenario.winRank == null ? "" : `<span class="badge win-rank-badge" title="Ranked #${scenario.winRank} of ${total} scenarios by ${seasons.length}-yr win rate">Win #${scenario.winRank}/${total}</span>`}
  </span>`;
}

function renderBacktest() {
  const sort = document.querySelector("[name=strategy-sort]:checked").value;
  const rows = Object.keys(cohortLabels).flatMap((rule) => Object.keys(markets).map((market) =>
    ({ key: `${rule}-${market}`, rule, market, stats: bankroll[rule][market] })));
  rows.sort((a, b) => (b.stats[sort] ?? -Infinity) - (a.stats[sort] ?? -Infinity));
  const open = new Set([...byId("strategy-list").querySelectorAll("[open]")].map((row) => row.dataset.strategy));
  byId("coverage").textContent = `${seasons[0].season}–${seasons.at(-1).season} · O-Line Size + Injuries`;
  byId("strategy-list").innerHTML = rows.map(({ key, rule, market, stats }, index) => `
    <details class="panel strategy-card" data-strategy="${key}" ${open.has(key) ? "open" : ""}>
      <summary>
        <span class="strategy-name"><span class="rank">#${index + 1}</span>${strategyIcon(strategyFamily(rule))}<strong>${cohortLabels[rule]}</strong>
          <span class="badge signal">${marketPills[market]}</span></span>
        <span class="strategy-metrics">
          <span><small>Net profit</small><strong class="${tone(stats.net_cents)}">${funds(stats.net_cents)}</strong>
            <small>${pct(stats.roi_pct)} ROI</small></span>
          <span><small>Win rate</small><strong>${pct(stats.win_pct)}</strong>
            <small>${record(stats)} · ${stats.profitable_seasons}/${stats.by_season.length} profitable yrs</small></span>
        </span>
        ${rule === "buffalo_stampede" ? `<span class="strategy-sample muted fine">${stats.bets}-game sample</span>` : ""}
      </summary>
      <div class="strategy-seasons"><p class="muted fine">By season · wins–losses–pushes</p>
        ${stats.by_season.map((year) => statRow(year.season, year, true)).join("")}</div>
    </details>`).join("");
}

function seasonAt(select) {
  return seasons.find((season) => season.season === Number(select.value));
}

function fillSelect(select, entries) {
  const previous = select.value;
  select.replaceChildren(...entries.map(([value, label]) => new Option(label, value)));
  if (entries.some(([value]) => String(value) === previous)) {
    select.value = previous;
  } else if (entries.length) {
    select.value = entries.at(-1)[0];
  }
}

function refreshWeeks(prefix, reset = false) {
  const season = seasonAt(byId(prefix + "-season"));
  const select = byId(prefix + "-week");
  if (reset) select.replaceChildren();
  fillSelect(select, (season?.weeks ?? []).map((week) => [week.week, weekName(week)]));
}

function historicalRoi(market, rule) {
  return bankroll[rule][market].roi_pct ?? -Infinity;
}

function spreadForSide(game, side) {
  if (!Number.isFinite(game.spread_line)) return null;
  return side === "home" ? -game.spread_line : game.spread_line;
}

function marketRole(game, market) {
  if (!game.pick_side) return "";
  const other = game.pick_side === "home" ? "away" : "home";
  const sides = game.betting[market];
  return sides[game.pick_side].underdog ? "DOG" : sides[other].underdog ? "FAV" : "";
}

function recommendations(game) {
  if (!game.pick_side) return [];
  return Object.keys(markets).flatMap((market) => {
    const ticket = game.betting[market][game.pick_side];
    const line = market === "ats" ? spreadForSide(game, game.pick_side) : null;
    if (!ticket.odds || (market === "ats" && line == null)) return [];
    const signals = game.signals[market];
    const rules = [];
    if (signals.buffalo_stampede) rules.push("buffalo_stampede");
    if (signals.great_wall_dog) rules.push("great_wall_dog");
    if (signals.chemistry) {
      rules.push(signals.chemistry_dog ? "chemistry_dog" : signals.trench_bullies_fav ? "trench_bullies_fav" : "chemistry");
    }
    if (!rules.length) return [];
    const rule = rules.reduce((best, candidate) =>
      historicalRoi(market, candidate) > historicalRoi(market, best) ? candidate : best);
    return [{ market, ticket, rules, rule, line }];
  });
}

function passReason(game) {
  const { pick, grade_gap: gap } = game.predictions[variant];
  if (!pick) return gap === 0 ? "The O-Line grades are tied." : "One or both O-Line grades are unavailable.";
  const tickets = Object.values(game.betting).map((sides) => sides[game.pick_side]);
  if (!tickets.some((ticket) => ticket.odds)) return "No usable market price for the O-Line pick.";
  const edge = game.signals.moneyline.chemistry;
  if (edge) return "Better chemistry, but no usable line for that market.";
  if (gap >= 10 && tickets.some((ticket) => ticket.underdog)) return "Size and underdog signal, but no usable price for that market.";
  if (gap >= 10) return "Big line-size gap, but no priced underdog or better chemistry.";
  return `No better chemistry and the O-Line gap is under 10 points (+${decimal(gap)}).`;
}

function slateSide(game, side) {
  const team = game[side + "_team"];
  const grade = game[side + "_line"]?.[variant]?.grade;
  const chemistry = game[side + "_chemistry"];
  const ml = american(game.betting.moneyline[side].odds);
  const ats = american(game.betting.ats[side].odds);
  const line = spreadForSide(game, side);
  const spread = line == null ? "—" : line === 0 ? "PK" : `${line > 0 ? "+" : "−"}${decimal(Math.abs(line))}`;
  return `<div class="side">
    <div class="slate-side-label">${side === "away" ? "Away" : "Home"}</div>
    <h4>${escapeHtml(teams[team] || team)}</h4>
    <div class="slate-side-grades">
      <span>Grade <strong>${decimal(grade)}</strong></span>
      <span>Chemistry <strong>${chemistry == null ? "—" : pct(100 * chemistry / chemistryMax)}</strong></span>
    </div>
    <dl class="slate-odds">
      <div><dt>ML</dt><dd>${ml}</dd></div>
      <div><dt>Spread</dt><dd>${spread}${line != null && ats !== "—" ? ` (${ats})` : ""}</dd></div>
    </dl>
  </div>`;
}

function spreadAngle({ ticket, rule, line }, stats, game) {
  const other = game.betting.moneyline[game.pick_side].odds;
  if (rule === "chemistry_dog" && stats.win_pct > bankroll.great_wall_dog.ats.win_pct) return "Top historical underdog ATS rate";
  if (line > 0) return "Can cover without winning";
  if (line <= -1 && other && ticket.odds > other) return "Better payout, but needs margin";
  if (line < 0) return "Must win by enough points";
  return "No points given or taken";
}

function betLabel({ market, line }) {
  return market === "ats" ? `Spread ${line ? american(line) : "PK"}` : "Moneyline";
}

function signedPct(value, digits) {
  return `${value > 0 ? "+" : ""}${pct(value, digits)}`;
}

function proofPill(label, period, stats) {
  const roi = stats.roi_pct == null ? "ROI unavailable" : `${signedPct(stats.roi_pct)} ROI`;
  return `<span class="badge" title="${period}: ${pct(stats.win_pct)} win rate · ${roi}">${label}: <strong>${pct(stats.win_pct, 1)}</strong> (${signedPct(stats.roi_pct, 1)} ROI)</span>`;
}

function slateOption(team, option, game, showRule, topPick) {
  const { market, ticket, line, rule } = option;
  const stats = bankroll[rule][market];
  const latest = stats.by_season.at(-1);
  const vet = game.vet_line_edge ? stats.with_vet_line : null;
  const vetProof = vet ? `<p class="vet-line-proof fine"><strong>With Vet Line:</strong> ${vet.bets
    ? `${pct(vet.win_pct)}${vet.win_pct == null ? "" : " wins"} (${vet.roi_pct > 0 ? "+" : ""}${pct(vet.roi_pct)} ROI · ${vet.bets} ${vet.bets === 1 ? "bet" : "bets"})`
    : "No settled bets"}</p>` : "";
  return `<div class="recommendation${topPick ? " recommendation-top" : ""}">
    <div class="pick-heading"><strong>Pick: Bet ${team} ${betLabel(option)} (${american(ticket.odds)})</strong>
      ${topPick ? '<span class="badge top-pick-badge">TOP PICK</span>' : ""}</div>
    ${market === "ats" ? `<p class="market-angle fine">${spreadAngle(option, stats, game)}</p>` : ""}
    ${showRule ? `<p class="muted fine">${cohortLabels[rule]}</p>` : ""}
    <div class="proof-badges">
      ${proofPill(`${stats.by_season.length}Y`, `${stats.by_season.length}-year backtest`, stats)}
      ${latest ? proofPill(`'${String(latest.season).slice(-2)}`, latest.season, latest) : ""}
    </div>
    ${vetProof}
  </div>`;
}

function forcedBet(game) {
  const { pick } = game.predictions[variant];
  if (!pick) return '<p class="forced-bet fine"><strong>If forced to bet:</strong> No higher-graded O-Line to take.</p>';
  const odds = game.betting.moneyline[game.pick_side]?.odds;
  const stats = bankroll.all.moneyline;
  const roi = stats.roi_pct == null ? "ROI unavailable" : `${stats.roi_pct > 0 ? "+" : ""}${pct(stats.roi_pct)} ROI`;
  return `<p class="forced-bet fine"><strong>If forced to bet:</strong> ${escapeHtml(teams[pick] || pick)} ML
    (${odds ? american(odds) : "no price available"}) · ${strategies.all} ${stats.by_season.length}-yr:
    ${stats.win_pct == null ? "Win rate unavailable" : `${pct(stats.win_pct)} win rate`}
    (${roi}) · Still a pass.</p>`;
}

function strategyTrigger(rule, showName = false, role = "") {
  const label = strategies[rule] || contextLabels[rule];
  return `<button type="button" class="strategy-trigger" data-rule="${rule}" aria-expanded="false" aria-describedby="meaning-${rule}"${showName ? "" : ` aria-label="${label}${role ? ` (${role})` : ""}"`}>${strategyIcon(rule)}${showName ? label : ""}${role ? `<span class="badge strategy-role">${role}</span>` : ""}</button>`;
}

function strategyHeader(primary, picks, game, top) {
  const family = primary ? strategyFamily(primary.rule) : "all";
  const role = (rule) => rule === "chemistry" ? marketRole(game, primary.market) : "";
  const extras = [...new Set(picks.flatMap(({ rules }) => rules.map(strategyFamily)))].filter((rule) => rule !== family);
  const stampede = family === "buffalo_stampede";
  const secondary = stampede ? extras.filter((rule) => rule !== "great_wall_dog" && rule !== "chemistry") : extras;
  if (game.vet_line_edge) secondary.push("vet_line");
  if (primary && game.travel?.direction === "west") secondary.push("jet_lag");
  const stayAway = primary ? "" : '<span class="badge stay-away-badge">STAY AWAY</span>';
  const ranks = scenarioRankBadges(top?.scenario);
  return `<header class="slate-strategy${stampede ? " slate-strategy-stampede" : primary ? "" : " slate-strategy-pass"}">
    <div class="slate-strategy-main">
      <h3>${strategyTrigger(family, true, role(family))}</h3>
      ${secondary.length ? `<span class="slate-strategy-extras"><span aria-hidden="true">+</span>${secondary.map((rule) => strategyTrigger(rule, rule === "vet_line", role(rule))).join("")}${stayAway}</span>` : stayAway}
    </div>
    ${ranks}
    <div class="strategy-tip" role="tooltip" hidden></div>
  </header>`;
}

let activeStrategyTip = null;
let strategyTipPinned = false;

function showStrategyTip(trigger, pinned = false) {
  if (activeStrategyTip) {
    activeStrategyTip.setAttribute("aria-expanded", "false");
    activeStrategyTip.closest(".slate-strategy").querySelector(".strategy-tip").hidden = true;
  }
  activeStrategyTip = trigger;
  strategyTipPinned = pinned;
  if (!trigger) return;
  const tip = trigger.closest(".slate-strategy").querySelector(".strategy-tip");
  const rule = trigger.dataset.rule;
  tip.textContent = `${strategies[rule] || contextLabels[rule]}: ${byId(`meaning-${rule}`).textContent}`;
  tip.hidden = false;
  trigger.setAttribute("aria-expanded", "true");
}

function closedGameStatus(game) {
  if (game.game_status === "post") return "FINAL";
  if (game.game_status === "in") return "LIVE";
  if (slate.mode === "live" && Date.parse(game.kickoff) <= Date.now()) return "CLOSED";
  return "";
}

function gameStatusBadge(status, detail = "") {
  return status ? `<span class="badge game-status">${status}${detail ? ` · ${escapeHtml(detail)}` : ""}</span>` : "";
}

function slateCard({ game, picks, top }, pass) {
  const { pick, grade_gap: gap } = game.predictions[variant];
  const team = escapeHtml(pick);
  const travel = game.travel;
  const mixedRules = picks.some(({ rule }) => rule !== top?.rule);
  const betterChemistry = picks.some(({ rules }) => rules.some((rule) => strategyFamily(rule) === "chemistry"));
  const status = closedGameStatus(game);
  const detail = status === "LIVE" ? game.status_detail : "";
  return `<article class="panel slate-card${status ? " game-closed" : ""}">
    ${strategyHeader(pass ? null : top, pass ? [] : picks, game, top)}
    <div class="slate-date"><time class="muted fine" datetime="${escapeHtml(game.gameday)}">${dateFormat.format(new Date(game.gameday + "T12:00:00Z"))}</time>${gameStatusBadge(status, detail)}</div>
    <div class="match-sides">${slateSide(game, "away")}${slateSide(game, "home")}</div>
    ${pass || `<p class="pick-why fine"><strong>Why ${team}:</strong> +${decimal(gap)} pt O-Line gap${betterChemistry ? " · better chemistry" : ""}.</p>
    ${picks.map((option) => slateOption(team, option, game, mixedRules, option === top)).join("")}`}
    ${travel ? `<p class="context-line"><span class="badge signal">${travel.direction === "west" ? "East→West" : "West→East"}</span></p>` : ""}
  </article>`;
}

function renderTopBets(rows, live) {
  const bets = rows.flatMap(({ game, picks }) =>
    picks.filter(({ scenario }) => scenario).map((option) => ({ team: game.predictions[variant].pick, option, status: closedGameStatus(game) })));
  bets.sort((a, b) => a.option.scenario.rank - b.option.scenario.rank);
  const topFive = bets.slice(0, 5);
  const reviewNote = topFive.some(({ option }) => option.scenario.rank > playRoiCutoff)
    ? " Red picks are for review only." : "";
  byId("top-bets-note").textContent = !bets.length ? "No qualifying bets with a matching ROI scenario."
    : (live ? "Ranked by historical scenario ROI. Started games stay listed for review."
      : "Archived slate preview · ranked by historical scenario ROI.") + reviewNote;
  byId("top-bets-list").innerHTML = topFive.map(({ team, option, status }, index) => `
    <li class="${roiTierClass(option.scenario.rank)}"><span class="rank">#${index + 1}</span>
      <strong>${escapeHtml(team)} ${betLabel(option)} (${american(option.ticket.odds)})</strong>
      ${gameStatusBadge(status)}
      <span class="badge">ROI #${option.scenario.rank}/${roiScenarios.length} (${signedPct(option.scenario.stats.roi_pct)})</span></li>`).join("");
  byId("top-bets-list").hidden = !bets.length;
}

function renderSlate() {
  if (!slate) return;
  showStrategyTip(null);
  const live = slate.mode === "live";
  const season = seasonAt(byId("preview-season"));
  const week = season?.weeks.find((entry) => entry.week === Number(byId("preview-week").value));
  byId("preview-selectors").hidden = live;
  byId("slate-banner").textContent = live ? `${staticHosting ? "Published NFL Slate" : "Live NFL Slate"} — Week ${slate.week}, ${slate.season}`
    : week ? `${slate.reason === "espn_unavailable" ? "Live Slate Unavailable" : "Offseason / No Live Odds"} — Previewing Latest Weekly Slate (Week ${week.week}, ${season.season})`
    : "No historical weekly slate is available.";
  const games = live ? slate.games : (week?.games ?? []).filter((game) => game.result !== "pending");
  const projectionYears = live ? [...new Set(games.flatMap((game) => [game.away_grade_season, game.home_grade_season])
    .filter((year) => year != null))].sort() : [];
  const archiveNote = `Grades and chemistry use ${projectionYears.join(", ") || "archived"} projections, not live lineups.`;
  byId("slate-note").textContent = live
    ? `ESPN prices can change. Closed games show the last recorded pregame quote or ESPN’s closing price when available. ${archiveNote} Win rates come from backtests, not this game's odds.`
    : "These games are not open for betting. Win rates are backtest results for each rule and market, not odds of winning this game.";
  const rows = games.map((game) => {
    const picks = recommendations(game).map((option) => ({ ...option, scenario: scenarioForBet(option, game) }));
    const top = picks.reduce((best, option) =>
      (option.scenario?.rank ?? Infinity) < (best?.scenario.rank ?? Infinity) ? option : best, null);
    return { game, picks, top };
  });
  const strength = (row) => new Set(row.picks.flatMap(({ rules }) => rules.map(strategyFamily))).size;
  const rank = (row) => row.top?.scenario?.rank ?? Infinity;
  const ranked = rows.filter(({ picks }) => picks.length).sort((a, b) => rank(a) - rank(b) || strength(b) - strength(a) ||
    b.game.predictions[variant].grade_gap - a.game.predictions[variant].grade_gap);
  const playing = ranked.filter((row) => rank(row) <= playRoiCutoff);
  const passing = rows.filter((row) => rank(row) > playRoiCutoff);
  renderTopBets(ranked, live);
  byId("play-title").textContent = `Play These Games (${playing.length})`;
  byId("play-list").innerHTML = playing.map((row) => slateCard({
    ...row, picks: row.picks.filter(({ scenario }) => scenario && scenario.rank <= playRoiCutoff),
  })).join("") || `<p class="panel muted">No picks meet the ROI #${playRoiCutoff} cutoff on this slate.</p>`;
  byId("pass-title").textContent = `Stay Away (${passing.length})`;
  byId("pass-list").innerHTML = passing.map((row) => {
    if (!row.picks.length) return slateCard(row, `<p class="muted fine">${passReason(row.game)}</p>${forcedBet(row.game)}`);
    const reason = row.top ? `Best qualifying bet is ROI #${rank(row)}/${roiScenarios.length} — past the #${playRoiCutoff} cutoff.`
      : "No qualifying bet has a historical ROI rank.";
    return slateCard(row, `<p class="muted fine">${reason}</p>`);
  }).join("") || '<p class="muted fine">No games in this group.</p>';
}

async function loadSlate(refresh = false) {
  const button = byId("refresh-slate");
  button.disabled = true;
  byId("slate-banner").textContent = staticHosting ? "Loading the published slate…" : "Checking the ESPN scoreboard…";
  try {
    if (staticHosting) {
      slate = await publishedData("upcoming.json");
    } else {
      try {
        slate = await api(`./api/upcoming${refresh ? "?refresh=1" : ""}`);
      } catch {
        slate = await publishedData("upcoming.json");
      }
    }
  } catch {
    slate = { mode: "preview", reason: "espn_unavailable" };
  } finally {
    button.disabled = false;
  }
  if (slate.mode === "preview" && slate.season != null) {
    byId("preview-season").value = slate.season;
    refreshWeeks("preview");
    byId("preview-week").value = slate.week;
  }
  renderSlate();
}

function badge(status, name = "") {
  const tone = { Out: "out", Doubtful: "doubtful", Questionable: "questionable" }[status] || "";
  const label = status ? name ? `${name}: ${status}` : status : "Not listed";
  return `<span class="badge ${escapeHtml(tone)}">${escapeHtml(label)}</span>`;
}

function american(odds) {
  return Number.isFinite(odds) ? `${odds > 0 ? "+" : "−"}${Math.abs(odds)}` : "—";
}

function travelTag(travel) {
  if (travel.direction === "west") return `${jetLagBonus} · ${travel.zones} zones west`;
  return `Travel · ${travel.zones} zones east${travel.early_et ? " · 1 p.m. ET" : ""}`;
}

function matchupSide(game, side) {
  const team = game[side + "_team"];
  const line = game[side + "_line"];
  const chemistry = game[side + "_chemistry"];
  const injuries = (line?.players ?? []).filter((player) => player.injury_status);
  const coverage = line?.injury_report_coverage;
  const note = !line ? "No prior-game projection" : coverage === "missing" ? "No usable injury report"
    : coverage === "untimestamped" ? "Report not timestamped" : !injuries.length ? "No listed line injuries" : "";
  return `<div class="side">
    <div class="side-head"><h3>${escapeHtml(teams[team] || team)}</h3><span>${side === "away" ? "Away" : "Home"}</span></div>
    <dl>
      <div class="line-measure"><dt>O-Line Grade</dt><dd>${decimal(line?.[variant]?.grade)}</dd><dd class="line-size">${sizing(line?.[variant])}</dd></div>
      <div class="line-measure"><dt>Chemistry</dt><dd>${chemistry === null ? "—" : `${decimal(100 * chemistry / chemistryMax, 0)}%`}</dd>
      <dd class="line-size">ML ${american(game.betting.moneyline[side].odds)} · ATS ${american(game.betting.ats[side].odds)}</dd></div>
    </dl>
    ${injuries.length ? `<div class="badge-list">${injuries.map((p) => badge(p.injury_status, p.name)).join("")}</div>` : ""}
    ${note ? `<p class="badge-list muted fine">${note}</p>` : ""}
  </div>`;
}

function matchupCard(game) {
  const { pick, grade_gap: gap } = game.predictions[variant];
  const actual = game.winner ? `${teams[game.winner] || game.winner} won`
    : game.result === "tie" ? "Tie" : "Pending";
  const scoreline = game.away_score === null ? "" :
    ` · ${escapeHtml(game.away_team)} ${escapeHtml(game.away_score)}–${escapeHtml(game.home_score)} ${escapeHtml(game.home_team)}`;
  const spread = game.spread_line === null ? "No spread available" : game.vegas_favorite
    ? `${game.vegas_favorite} −${Math.abs(game.spread_line)}` : "Pick’em";
  const travel = game.travel;
  const wallMarkets = Object.keys(markets).filter((market) => game.signals[market].great_wall_dog);
  const chemistryRoles = Object.keys(markets).map((market) => marketRole(game, market));
  const chemistryTag = chemistryRoles.every((role) => role === chemistryRoles[0])
    ? chemistryRoles[0]
    : Object.keys(markets).map((market, index) => chemistryRoles[index] ? `${marketPills[market]} ${chemistryRoles[index]}` : "").filter(Boolean).join(" / ");
  const tags = [
    wallMarkets.length ? `${strategies.great_wall_dog} · ${wallMarkets.map((market) => marketPills[market]).join(" / ")}` : "",
    game.signals.moneyline.chemistry ? `${strategies.chemistry}${chemistryTag ? ` · ${chemistryTag}` : ""}` : "",
    travel ? travelTag(travel) : "",
  ].filter(Boolean);
  const results = [["moneyline", "ML"], ["ats", "ATS"]].map(([key, label]) => {
    const ticket = game.betting[key][game.pick_side];
    const net = ticket?.profit_cents;
    const result = ticket?.outcome === "push" ? "Push · $0" : net != null ? funds(net)
      : game.result === "pending" && pick ? "Pending" : "—";
    return `<strong class="${tone(net)}">${label}: ${result}</strong>`;
  }).join("");
  return `<article class="panel">
    <div class="match-top"><span class="muted">${dateFormat.format(new Date(game.gameday + "T12:00:00Z"))}</span>
      <strong>${escapeHtml(actual)}${scoreline}</strong></div>
    ${tags.length ? `<div class="badge-list">${tags.map((tag) => `<span class="badge signal">${tag}</span>`).join("")}</div>` : ""}
    <div class="match-sides">${matchupSide(game, "away")}${matchupSide(game, "home")}</div>
    <div class="match-bottom"><span>${strategies.all} pick: <strong>${escapeHtml(pick ? teams[pick] || pick : "No pick")}</strong>
      ${gap === null ? "" : `<span class="muted">· ${decimal(gap)} pt gap</span>`}</span></div>
    <div class="match-bottom spread-context"><span>Vegas spread: <strong>${escapeHtml(spread)}</strong></span></div>
    <div class="match-bottom spread-context"><span class="muted">$100 bet results</span><div class="ticket-results">${results}</div></div>
  </article>`;
}

function renderMatchups() {
  const season = seasonAt(byId("match-season"));
  const week = season.weeks.find((entry) => entry.week === Number(byId("match-week").value));
  const schedule = week?.games ?? [];
  byId("match-context").textContent = `${schedule.length} ${schedule.length === 1 ? "game" : "games"} · Underdog badges are market-specific`;
  byId("match-list").innerHTML = schedule.map(matchupCard).join("") || '<p class="panel">No games for this week.</p>';
}

function playerList(players) {
  if (!players.length) return '<p class="muted fine">No players in this group.</p>';
  return `<ul class="players">${players.map((player) => `
    <li>
      <span><strong>${escapeHtml(player.name)}</strong> · ${escapeHtml(player.position)}</span>
      <span class="muted">${sizing(player)} · ${decimal(player.projected_snap_share * 100)}% snaps</span>
      ${badge(player.injury_status)}
    </li>`).join("")}</ul>`;
}

function teamCard(team, index, snapshot) {
  const { ol, week } = snapshot || {};
  return `<details class="team panel">
    <summary>
      <span class="rank">#${index + 1}</span>
      <span class="team-name"><strong>${escapeHtml(team.team)} · ${escapeHtml(teams[team.team] || team.team)}</strong><small>${sizing(team)}</small></span>
      <span class="rank-grade">${decimal(team.grade)}<small>${pct(team.chemistry_pct)} chemistry</small></span>
    </summary>
    <div class="rotation">${snapshot ? `
      <p class="muted fine">Week ${escapeHtml(week)} projection · share of projected group snaps</p>
      <h3>Guards and tackles</h3>${playerList(ol.players)}
      <h3>Centers <span class="muted">(not graded)</span></h3>${playerList(ol.centers.players)}
    ` : '<p class="muted">No regular-season rotation available.</p>'}</div>
  </details>`;
}

function renderGrades() {
  const season = seasonAt(byId("grade-season"));
  const snapshots = new Map();
  for (const week of season.weeks) {
    for (const game of week.games) {
      if (game.game_type !== "REG" || game.result === "pending") continue;
      for (const side of ["home", "away"]) {
        const ol = game[side + "_line"];
        if (ol?.size_and_injury) {
          snapshots.set(ol.team, { ol, week: week.week });
        }
      }
    }
  }
  const rankings = [...season.rankings];
  if (byId("grade-order").value === "chemistry") {
    rankings.sort((a, b) => (b.chemistry_pct ?? -1) - (a.chemistry_pct ?? -1) || b.grade - a.grade);
  }
  byId("grade-list").innerHTML = rankings.map((team, index) => teamCard(team, index, snapshots.get(team.team))).join("")
    || '<p class="panel">No ranked teams this season.</p>';
}

function showView(next) {
  const changed = next !== view;
  view = next;
  for (const button of nav) {
    const active = button.dataset.view === view;
    if (active) button.setAttribute("aria-current", "page");
    else button.removeAttribute("aria-current");
    byId(button.dataset.view).hidden = !active || !seasons.length;
  }
  if (changed) window.scrollTo(0, 0);
}

function status(message, error = false) {
  byId("status").textContent = message;
  byId("status").hidden = !message;
  byId("status").classList.toggle("error", error);
}

async function api(path, options) {
  const response = await fetch(path, options);
  const data = await response.json();
  if (!response.ok) throw new Error(data.error || `Request failed (${response.status}).`);
  return data;
}

function publishedData(filename) {
  return api(`./data/${filename}?t=${Date.now()}`, { cache: "no-store" });
}

async function load() {
  let data;
  try {
    data = await api("./api/data");
    staticHosting = false;
  } catch (error) {
    try {
      data = await publishedData("backtest_results.json");
    } catch {
      throw error;
    }
    staticHosting = true;
  }
  if (!data.seasons?.length) throw new Error("No seasons in the backtest bundle.");
  if (data.schema_version !== 3) throw new Error("Refresh the data to build the O-Line bankroll backtest.");
  byId("refresh").hidden = staticHosting;
  byId("refresh-slate").hidden = staticHosting;
  const snapshot = byId("snapshot-time");
  const timestamp = Date.parse(data.generated_at);
  snapshot.hidden = !staticHosting || !Number.isFinite(timestamp);
  snapshot.textContent = snapshot.hidden ? "" : `Data refreshed ${new Date(timestamp).toLocaleString()}`;
  bankroll = data.bankroll;
  travelBacktest = data.travel_backtest;
  chemistryMax = data.model.chemistry_total_overlap;
  seasons = data.seasons;
  const options = seasons.map((season) => [season.season, season.season]);
  fillSelect(byId("match-season"), options);
  fillSelect(byId("preview-season"), options);
  fillSelect(byId("grade-season"), options);
  refreshWeeks("match");
  refreshWeeks("preview");
  renderBacktest();
  roiScenarios = rankRoiScenarios();
  renderRoiChart();
  renderTravel();
  renderMatchups();
  renderGrades();
  showView(view);
  await loadSlate();
}

nav.forEach((button) => button.addEventListener("click", () => showView(button.dataset.view)));
byId("match-season").addEventListener("change", () => {
  refreshWeeks("match", true);
  renderMatchups();
});
byId("match-week").addEventListener("change", renderMatchups);
byId("grade-season").addEventListener("change", renderGrades);
byId("grade-order").addEventListener("change", renderGrades);
byId("travel-cohort").addEventListener("change", renderTravel);
byId("travel-market").addEventListener("change", renderTravel);
document.querySelectorAll("[name=strategy-sort]").forEach((input) => input.addEventListener("change", renderBacktest));
byId("preview-season").addEventListener("change", () => {
  refreshWeeks("preview", true);
  renderSlate();
});
byId("preview-week").addEventListener("change", renderSlate);
byId("refresh-slate").addEventListener("click", () => loadSlate(true));

byId("this-week").addEventListener("pointerover", (event) => {
  const trigger = event.target.closest(".strategy-trigger");
  if (event.pointerType === "mouse" && trigger && !strategyTipPinned && trigger !== activeStrategyTip) {
    showStrategyTip(trigger);
  }
});
byId("this-week").addEventListener("pointerout", (event) => {
  if (event.pointerType !== "mouse" || !activeStrategyTip || strategyTipPinned) return;
  const tip = activeStrategyTip.closest(".slate-strategy").querySelector(".strategy-tip");
  const isTipArea = (node) => activeStrategyTip.contains(node) || tip.contains(node);
  if (isTipArea(event.target) && !isTipArea(event.relatedTarget)) showStrategyTip(null);
});
document.addEventListener("click", (event) => {
  const trigger = event.target.closest(".strategy-trigger");
  if (trigger) showStrategyTip(strategyTipPinned && trigger === activeStrategyTip ? null : trigger, true);
  else if (activeStrategyTip && !event.target.closest(".strategy-tip")) showStrategyTip(null);
});
document.addEventListener("keydown", (event) => {
  if (event.key === "Escape" && activeStrategyTip) showStrategyTip(null);
});

async function initialize() {
  const refresh = byId("refresh");
  refresh.disabled = true;
  try {
    await load();
    status("");
  } catch (error) {
    status(error.message, true);
  } finally {
    refresh.disabled = false;
  }
}

byId("refresh").addEventListener("click", async () => {
  if (staticHosting) return;
  const refresh = byId("refresh");
  refresh.disabled = true;
  status("Refreshing sources and rebuilding the backtest…");
  window.scrollTo(0, 0);
  try {
    await api("./api/refresh", { method: "POST", headers: { "Content-Type": "application/json" }, body: "{}" });
    await load();
    status("Backtest updated.");
  } catch (error) {
    status(error.message, true);
  } finally {
    refresh.disabled = false;
  }
});

document.querySelectorAll("[data-strategy-icon]").forEach((label) => {
  label.insertAdjacentHTML("afterbegin", strategyIcon(label.dataset.strategyIcon));
});
initialize();
