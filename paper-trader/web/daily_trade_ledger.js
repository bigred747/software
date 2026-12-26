/**
 * DailyTradeLedger — real paper fills only · closed bars · Live locked.
 * Persists in localStorage and syncs via BroadcastChannel desk_tools_sync_v216.
 * Never invents trades.
 */
(function (root) {
  "use strict";

  var STORAGE_KEY = "paper_trader_daily_ledger_v216";
  var CHANNEL = "desk_tools_sync_v216";
  var MAX_DAYS = 60;
  var MAX_TRADES_PER_DAY = 200;

  function utcDayKey(ts) {
    var d = new Date(ts || Date.now());
    return d.toISOString().slice(0, 10);
  }

  function denverDayKey(ts) {
    try {
      var parts = new Intl.DateTimeFormat("en-CA", {
        timeZone: "America/Denver",
        year: "numeric",
        month: "2-digit",
        day: "2-digit",
      }).formatToParts(new Date(ts || Date.now()));
      var y = "",
        m = "",
        day = "";
      parts.forEach(function (p) {
        if (p.type === "year") y = p.value;
        if (p.type === "month") m = p.value;
        if (p.type === "day") day = p.value;
      });
      if (y && m && day) return y + "-" + m + "-" + day;
    } catch (e) {
      /* fall through */
    }
    return utcDayKey(ts);
  }

  function denverTime(ts) {
    try {
      return new Date(ts || Date.now()).toLocaleTimeString("en-US", {
        timeZone: "America/Denver",
        hour: "2-digit",
        minute: "2-digit",
        second: "2-digit",
        hour12: false,
      });
    } catch (e) {
      return new Date(ts || Date.now()).toISOString().slice(11, 19);
    }
  }

  function defaultStore() {
    return { version: 1, days: {}, open: {}, updated: 0 };
  }

  function load() {
    try {
      if (typeof localStorage === "undefined") return defaultStore();
      var raw = localStorage.getItem(STORAGE_KEY);
      if (!raw) return defaultStore();
      var parsed = JSON.parse(raw);
      if (!parsed || typeof parsed !== "object") return defaultStore();
      return Object.assign(defaultStore(), parsed, {
        days: parsed.days && typeof parsed.days === "object" ? parsed.days : {},
        open: parsed.open && typeof parsed.open === "object" ? parsed.open : {},
      });
    } catch (e) {
      return defaultStore();
    }
  }

  function save(store) {
    store.updated = Date.now();
    try {
      if (typeof localStorage !== "undefined") {
        var keys = Object.keys(store.days || {}).sort();
        if (keys.length > MAX_DAYS) {
          keys.slice(0, keys.length - MAX_DAYS).forEach(function (k) {
            delete store.days[k];
          });
        }
        localStorage.setItem(STORAGE_KEY, JSON.stringify(store));
      }
    } catch (e) {
      /* quota */
    }
    return store;
  }

  function DailyTradeLedger(options) {
    options = options || {};
    this.channelName = options.channel || CHANNEL;
    this.tabId = "ledger-" + Math.random().toString(36).slice(2, 9);
    this.store = load();
    this.channel = null;
    this.listeners = [];
    try {
      if (typeof BroadcastChannel !== "undefined") {
        this.channel = new BroadcastChannel(this.channelName);
        var self = this;
        this.channel.onmessage = function (event) {
          if (!event || !event.data) return;
          if (event.data.from === self.tabId) return;
          if (event.data.type !== "LEDGER_SYNC") return;
          if (event.data.payload) {
            self.store = Object.assign(defaultStore(), event.data.payload);
            save(self.store);
            self._notify();
          }
        };
      }
    } catch (e) {
      this.channel = null;
    }
  }

  DailyTradeLedger.prototype.subscribe = function (fn) {
    if (typeof fn !== "function") return function () {};
    this.listeners.push(fn);
    var self = this;
    return function () {
      self.listeners = self.listeners.filter(function (f) {
        return f !== fn;
      });
    };
  };

  DailyTradeLedger.prototype._notify = function (broadcast) {
    var self = this;
    this.listeners.forEach(function (fn) {
      try {
        fn(self.store);
      } catch (e) {
        /* ignore */
      }
    });
    if (broadcast !== false && this.channel) {
      try {
        this.channel.postMessage({
          type: "LEDGER_SYNC",
          from: this.tabId,
          payload: this.store,
        });
      } catch (e) {
        /* ignore */
      }
    }
    try {
      var engine = root.deskEngine || root.__DESK_ENGINE__;
      if (engine && engine.state) {
        engine.state.dailyLedger = this.daySummary(this.selectedDay || denverDayKey());
        if (typeof engine._persist === "function") engine._persist(true);
      }
    } catch (e) {
      /* ignore */
    }
  };

  DailyTradeLedger.prototype._persist = function (broadcast) {
    save(this.store);
    this._notify(broadcast !== false);
  };

  /**
   * Record a real paper fill. Never invent — requires ticker + side + price.
   */
  DailyTradeLedger.prototype.recordFill = function (input) {
    input = input || {};
    var ticker = String(input.ticker || input.symbol || "")
      .trim()
      .toUpperCase();
    var sideRaw = String(input.side || "").toLowerCase();
    var price = Number(input.price || input.entryPrice || input.exitPrice);
    if (!ticker || !(price > 0) || (sideRaw !== "buy" && sideRaw !== "sell")) {
      return null; // fail closed — never invent
    }

    var atMs =
      Number(input.at) > 1e12
        ? Number(input.at)
        : Number(input.at) > 0
          ? Number(input.at) * 1000
          : Date.now();
    var date = String(input.date || denverDayKey(atMs));
    var time = String(input.time || denverTime(atMs));
    var riskPct =
      input.riskPctUsed != null
        ? Number(input.riskPctUsed)
        : input.riskPct != null
          ? Number(input.riskPct)
          : null;
    var stamp =
      ticker +
      "|" +
      sideRaw +
      "|" +
      String(input.at || atMs) +
      "|" +
      String(price) +
      "|" +
      String(input.qty || input.positionUnits || "");

    if (!this.store.days[date]) this.store.days[date] = [];
    var dayRows = this.store.days[date];
    if (
      dayRows.some(function (row) {
        return row._stamp === stamp;
      })
    ) {
      return null; // duplicate real fill
    }

    var lessonTag = String(input.lessonTag || "");
    var tradeId = String(input.tradeId || "T" + atMs.toString(36) + "-" + dayRows.length);

    if (sideRaw === "buy") {
      var openRow = {
        tradeId: tradeId,
        date: date,
        time: time,
        ticker: ticker,
        side: "LONG",
        strategy: String(input.strategy || ""),
        entryPrice: price,
        exitPrice: null,
        stopLossATR: input.stopLossATR != null ? Number(input.stopLossATR) : null,
        riskPctUsed: riskPct,
        positionUnits: Number(input.positionUnits || input.qty || 0) || null,
        pnlDollars: null,
        pnlPct: null,
        edgeScoreAtEntry:
          input.edgeScoreAtEntry != null
            ? String(input.edgeScoreAtEntry)
            : input.edgeScore != null
              ? String(input.edgeScore) + "/7"
              : null,
        entropyAtEntry: input.entropyAtEntry != null ? Number(input.entropyAtEntry) : null,
        lessonTag: lessonTag || "OPEN",
        status: "OPEN",
        _stamp: stamp,
        at: atMs,
      };
      this.store.open[ticker] = Object.assign({}, openRow);
      dayRows.push(openRow);
    } else {
      var open = this.store.open[ticker] || null;
      var entry = open ? Number(open.entryPrice) : Number(input.entryPrice) || null;
      var units = open
        ? Number(open.positionUnits)
        : Number(input.positionUnits || input.qty) || null;
      var pnl =
        input.pnlDollars != null
          ? Number(input.pnlDollars)
          : input.pnl != null
            ? Number(input.pnl)
            : entry != null && units != null
              ? (price - entry) * units
              : null;
      var pnlPct =
        input.pnlPct != null
          ? Number(input.pnlPct)
          : entry > 0
            ? ((price - entry) / entry) * 100
            : null;
      if (!lessonTag) {
        if (input.breakerTripped) lessonTag = "BREAKER_TRIP_LESSON";
        else if (input.breakerWarning) lessonTag = "BREAKER_WARNING";
        else if (input.stopHit || /stop/i.test(String(input.reason || ""))) lessonTag = "STOP_HIT";
        else if (pnl != null && pnl > 0) lessonTag = "WIN";
        else lessonTag = "STOP_HIT";
      }
      var closeRow = {
        tradeId: open ? open.tradeId : tradeId,
        date: date,
        time: time,
        ticker: ticker,
        side: "LONG",
        strategy: String(input.strategy || (open && open.strategy) || ""),
        entryPrice: entry,
        exitPrice: price,
        stopLossATR:
          input.stopLossATR != null
            ? Number(input.stopLossATR)
            : open
              ? open.stopLossATR
              : null,
        riskPctUsed: riskPct != null ? riskPct : open ? open.riskPctUsed : null,
        positionUnits: units,
        pnlDollars: pnl,
        pnlPct: pnlPct != null ? Math.round(pnlPct * 100) / 100 : null,
        edgeScoreAtEntry: open ? open.edgeScoreAtEntry : input.edgeScoreAtEntry || null,
        entropyAtEntry: open ? open.entropyAtEntry : input.entropyAtEntry != null ? Number(input.entropyAtEntry) : null,
        lessonTag: lessonTag,
        status: "CLOSED",
        _stamp: stamp,
        at: atMs,
      };
      // Replace matching OPEN row for this tradeId, or append close.
      var replaced = false;
      if (open) {
        for (var i = 0; i < dayRows.length; i += 1) {
          if (dayRows[i].tradeId === open.tradeId && dayRows[i].status === "OPEN") {
            dayRows[i] = closeRow;
            replaced = true;
            break;
          }
        }
        // Also patch open day if buy was prior calendar day.
        Object.keys(this.store.days).forEach(function (d) {
          if (d === date) return;
          var rows = this.store.days[d] || [];
          for (var j = 0; j < rows.length; j += 1) {
            if (rows[j].tradeId === open.tradeId && rows[j].status === "OPEN") {
              rows[j] = Object.assign({}, closeRow, { date: d });
            }
          }
        }, this);
        delete this.store.open[ticker];
      }
      if (!replaced) dayRows.push(closeRow);
    }

    this.store.days[date] = dayRows.slice(-MAX_TRADES_PER_DAY);
    this._persist(true);
    return this.store.days[date][this.store.days[date].length - 1];
  };

  DailyTradeLedger.prototype.dayTrades = function (date) {
    var key = String(date || denverDayKey());
    return (this.store.days[key] || []).slice();
  };

  DailyTradeLedger.prototype.availableDays = function () {
    return Object.keys(this.store.days || {}).sort().reverse();
  };

  DailyTradeLedger.prototype.daySummary = function (date, extras) {
    extras = extras || {};
    var key = String(date || denverDayKey());
    var trades = this.dayTrades(key);
    var closed = trades.filter(function (t) {
      return t.status === "CLOSED" || (t.exitPrice != null && t.pnlDollars != null);
    });
    var wins = closed.filter(function (t) {
      return Number(t.pnlDollars) > 0 || t.lessonTag === "WIN";
    });
    var net = closed.reduce(function (sum, t) {
      return sum + (Number(t.pnlDollars) || 0);
    }, 0);
    var equity = Number(extras.equity);
    var startEquity = Number(extras.startEquity);
    var riskMode = extras.riskMode || "NORMAL";
    var baseRiskPct = Number(extras.baseRiskPct);
    if (!Number.isFinite(baseRiskPct)) {
      baseRiskPct = riskMode === "RECOVERY" ? 0.5 : riskMode === "BREAKER_LOCKED" ? 0 : 1.0;
    }
    var ddPct =
      startEquity > 0 && Number.isFinite(equity)
        ? Math.max(0, ((startEquity - equity) / startEquity) * 100)
        : Number(extras.drawdownPct) || 0;
    var headroom = Math.max(0, Math.round((5 - ddPct) * 100) / 100);
    var winRate = closed.length ? Math.round((wins.length / closed.length) * 1000) / 10 : null;
    var netPct =
      startEquity > 0 ? Math.round((net / startEquity) * 10000) / 100 : null;

    return {
      date: key,
      tradeCount: trades.length,
      closedCount: closed.length,
      openCount: trades.length - closed.length,
      winRate: winRate,
      netPnlDollars: Math.round(net * 100) / 100,
      netPnlPct: netPct,
      riskTier: baseRiskPct.toFixed(1) + "%",
      riskMode: riskMode,
      breakerHeadroomPct: headroom,
      trades: trades,
      detail:
        trades.length === 0
          ? "No real paper fills on " + key + " · never invent · Live locked"
          : trades.length +
            " fill" +
            (trades.length === 1 ? "" : "s") +
            " · " +
            (winRate != null ? winRate + "% win · " : "") +
            "net " +
            (net >= 0 ? "+" : "") +
            net.toFixed(2) +
            " · Risk " +
            baseRiskPct.toFixed(1) +
            "% · Headroom " +
            headroom +
            "%",
    };
  };

  DailyTradeLedger.prototype.exportCsv = function (date) {
    var summary = this.daySummary(date);
    var rows = summary.trades || [];
    var headers = [
      "tradeId",
      "date",
      "time",
      "ticker",
      "side",
      "strategy",
      "entryPrice",
      "exitPrice",
      "stopLossATR",
      "riskPctUsed",
      "positionUnits",
      "pnlDollars",
      "pnlPct",
      "edgeScoreAtEntry",
      "entropyAtEntry",
      "lessonTag",
      "status",
    ];
    var lines = [headers.join(",")];
    rows.forEach(function (t) {
      lines.push(
        headers
          .map(function (h) {
            var v = t[h];
            if (v == null) return "";
            var s = String(v);
            if (/[",\n]/.test(s)) return '"' + s.replace(/"/g, '""') + '"';
            return s;
          })
          .join(",")
      );
    });
    return {
      filename: "paper-trades-" + summary.date + ".csv",
      csv: lines.join("\n"),
      rowCount: rows.length,
    };
  };

  DailyTradeLedger.prototype.downloadCsv = function (date) {
    var pack = this.exportCsv(date);
    if (typeof document === "undefined") return pack;
    try {
      var blob = new Blob([pack.csv], { type: "text/csv;charset=utf-8" });
      var url = URL.createObjectURL(blob);
      var a = document.createElement("a");
      a.href = url;
      a.download = pack.filename;
      a.rel = "noopener";
      document.body.appendChild(a);
      a.click();
      setTimeout(function () {
        URL.revokeObjectURL(url);
        a.remove();
      }, 0);
    } catch (e) {
      /* ignore */
    }
    return pack;
  };

  root.DailyTradeLedger = DailyTradeLedger;
  root.dailyTradeLedger = new DailyTradeLedger();
  root.DAILY_LEDGER_KEY = STORAGE_KEY;
})(typeof window !== "undefined" ? window : globalThis);
