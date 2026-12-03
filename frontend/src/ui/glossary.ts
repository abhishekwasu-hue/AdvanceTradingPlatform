/**
 * UI2-0 (UI v2 proposal §9 rule 1): the one glossary behind every "?" tooltip on v2 screens. Each entry is the term as
 * the screen shows it and ONE plain line of meaning (PROSE-2, owner 3 Dec: no how-it-works text) a new trader understands - no developer wording, no
 * advice. A page names a key (`glossary("pcr")`), never its own copy of the text, so a definition is fixed in one place.
 */
export interface GlossaryEntry {
  /** The term exactly as it appears on screen. */
  term: string;
  /** One plain line (PROSE-2). */
  definition: string;
}

export const GLOSSARY = {
  atm: { term: "ATM", definition: "At the money: the strike price closest to the current price of the index or stock." },
  atr: { term: "ATR", definition: "Average true range: the average size of one bar's move from high to low over recent bars." },
  basis: { term: "Basis", definition: "The gap between the price of a future and the price of the index or stock itself." },
  delta: { term: "Delta", definition: "How much an option's price moves when the index or stock moves by one point." },
  expectancy: { term: "Expectancy", definition: "The average result per closed trade." },
  gamma: { term: "Gamma", definition: "How much an option's delta changes when the index or stock moves by one point." },
  kelly: { term: "Kelly reference", definition: "A formula's share of capital per trade, read from your past wins and losses; not a position size." },
  "profit-factor": { term: "Profit factor", definition: "Money made on winning trades divided by money lost on losing trades." },
  "r-multiple": { term: "R", definition: "One R is the amount a trade risks from its entry to its stop." },
  "risk-of-ruin": { term: "Risk of ruin", definition: "The chance, from your past results, of the account falling a set amount below its start." },
  theta: { term: "Theta", definition: "How much an option's price changes in one day from time passing alone, with everything else the same." },
  vega: { term: "Vega", definition: "How much an option's price changes when implied volatility moves by one point." },
  breakeven: { term: "Breakeven", definition: "The price at expiry where the strategy ends with neither a profit nor a loss." },
  dte: { term: "DTE", definition: "Days to expiry: how many days are left until the contract's expiry." },
  margin: { term: "Margin", definition: "The money your broker blocks in your account while you hold a futures or options position." },
  "oi-change": { term: "OI change", definition: "How much open interest rose or fell since an earlier reading." },
  pop: { term: "Probability of profit", definition: "A model's estimate of the chance that the strategy ends with a profit at expiry." },
  premium: { term: "Net premium", definition: "What the legs collect minus what they pay." },
  sl: { term: "SL", definition: "A trigger order that sends a limit order once the price reaches your trigger price." },
  "sl-m": { term: "SL-M", definition: "A trigger order that sends a market order once the price reaches your trigger price." },
  "api-key": { term: "API key", definition: "A key from your broker that lets this app read your account and prices." },
  "booked-pnl": { term: "Booked P&L", definition: "Profit or loss on trades you have already closed today." },
  cnc: { term: "CNC", definition: "Cash and carry: a delivery trade in shares that you can hold beyond today." },
  "cool-down": { term: "Cool-down", definition: "A wait after a stop-out before a new entry in the same symbol is allowed." },
  "daily-loss-limit": { term: "Daily loss limit", definition: "The most you can lose in one day before new trades pause." },
  drawdown: { term: "Drawdown", definition: "How far your account fell from its highest point before it recovered." },
  ema: { term: "EMA", definition: "Exponential moving average: the average closing price of recent bars, with the newest bars counting most." },
  expiry: { term: "Expiry", definition: "The last day a futures or options contract trades." },
  greeks: { term: "Greeks", definition: "Delta, gamma, theta and vega of an option." },
  "gross-exposure": { term: "Gross exposure", definition: "The value of everything you hold, with long and short positions added together." },
  "india-vix": { term: "India VIX", definition: "The market's expected move of the main NSE index over the next 30 days." },
  iv: { term: "IV", definition: "Implied volatility: how much movement option prices are expecting." },
  lot: { term: "Lot", definition: "The fixed number of units in one futures or options contract." },
  ltp: { term: "LTP", definition: "Last traded price: the price of the most recent trade." },
  "max-loss": { term: "Max loss", definition: "The most this trade can lose if the price reaches your stop, including costs." },
  "max-pain": { term: "Max pain", definition: "The strike at which option holders as a whole would lose the most at expiry." },
  mis: { term: "MIS", definition: "Intraday trade: your broker closes it before the market closes on the same day." },
  nrml: { term: "NRML", definition: "A futures or options position you can hold overnight until expiry." },
  oi: { term: "OI", definition: "Open interest: the number of futures or options contracts still open." },
  "open-pnl": { term: "Open P&L", definition: "Profit or loss on positions you still hold." },
  paper: { term: "Paper", definition: "Practice trading with pretend money at real prices." },
  pcr: { term: "PCR", definition: "Put-call ratio: open interest in puts divided by open interest in calls." },
  "redirect-url": { term: "Redirect URL", definition: "The address your broker sends you back to after you log in." },
  "risk-in-use": { term: "Risk in use", definition: "How much of today's loss limit your losses so far have used." },
  "risk-at-stops": { term: "Risk at stops", definition: "What you would lose if every open position reached its stop now." },
  "reward-risk": { term: "R:R", definition: "Reward to risk: how much the trade can make at its target for every rupee it can lose at its stop." },
  rsi: { term: "RSI", definition: "Relative strength index: a line from 0 to 100 of how strongly the price moved lately." },
  session: { term: "Broker session", definition: "Your login with your broker for today." },
  sma: { term: "SMA", definition: "Simple moving average: the average closing price of the last bars, each bar counting the same." },
  "static-ip": { term: "Static IP", definition: "A fixed internet address registered with your broker." },
  stop: { term: "Stop", definition: "The price at which a trade is closed to limit the loss." },
  strike: { term: "Strike", definition: "The price at which an option can be exercised." },
  target: { term: "Target", definition: "The price at which a trade is closed to take the profit." },
  "todays-pnl": { term: "Today's P&L", definition: "Your profit or loss today: booked plus open." },
  totp: { term: "TOTP", definition: "A six-digit code from an authenticator app that changes every 30 seconds." },
  volume: { term: "Volume", definition: "How many shares or contracts traded in each bar." },
  vwap: { term: "VWAP", definition: "Volume-weighted average price of the day." },
  "win-rate": { term: "Win rate", definition: "The share of your closed trades that made a profit." },
  // M76 MP-14 L-2: the Copilot workspace's annotations (teach-on-chart) - plain structure words, no advice.
  "buyer-area": { term: "Buyer area", definition: "A price band the chart draws in green." },
  "seller-area": { term: "Seller area", definition: "A price band the chart draws in red." },
  "swing-hh": { term: "HH", definition: "Higher high: a swing high above the swing high before it." },
  "swing-hl": { term: "HL", definition: "Higher low: a swing low above the swing low before it." },
  "swing-lh": { term: "LH", definition: "Lower high: a swing high below the swing high before it." },
  "swing-ll": { term: "LL", definition: "Lower low: a swing low below the swing low before it." },
  bos: { term: "BOS", definition: "Break of structure: the price closed beyond the last swing in the trend's direction." },
  choch: { term: "CHoCH", definition: "Change of character: the price closed beyond the last swing against the trend." },
  "area-fresh": { term: "Fresh area", definition: "An area the price has not come back to since it formed." },
  "area-tested": { term: "Tested area", definition: "An area the price has come back to at least once since it formed." },
  "area-flipped": { term: "Flipped area", definition: "An area the price closed through and held beyond." },
  "area-broken": { term: "Broken area", definition: "An area the price closed through." },
  "rsi-divergence": { term: "RSI divergence", definition: "The price made a new swing high or low but RSI did not." },
  "structure-level": { term: "Structure level", definition: "The swing price beyond which the chart's structure changes." },
  // Owner CA-D3 (3 Nov): the method words of Analyze a chart, each behind a "?".
  handover: { term: "Handover", definition: "Control inside an area passes from one side to the other." },
  "commitment-candle": { term: "Commitment candle", definition: "A strong candle that closes firmly away from an area." },
  ltf: { term: "LTF", definition: "Lower timeframe: a smaller timeframe than the chart's own." },
  invalidation: { term: "Invalidation", definition: "The price where the read is proven wrong." },
  impulse: { term: "Impulse", definition: "A strong, fast leg of the price in one direction." },
  pullback: { term: "Pullback", definition: "A move against the last impulse." },
} as const satisfies Record<string, GlossaryEntry>;

export type GlossaryKey = keyof typeof GLOSSARY;

/** The entry for a key. Typed, so a page cannot name a term that has no definition. */
export function glossary(key: GlossaryKey): GlossaryEntry {
  return GLOSSARY[key];
}
