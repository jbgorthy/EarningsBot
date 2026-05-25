"""
Local web UI for browsing hype scan results.

Flask app that reads from SQLite and renders a filterable, sortable table
of scored tickers. Filters: market cap range, minimum hype score,
earnings date range, sector.
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from flask import Flask, render_template, request, jsonify
from common import db


def create_app() -> Flask:
    app = Flask(
        __name__,
        template_folder=os.path.join(os.path.dirname(__file__), "templates"),
    )

    @app.route("/")
    def index():
        return render_template("index.html")

    @app.route("/api/scans")
    def api_scans():
        """Return scored tickers with optional filters.

        Query params:
            min_score: int (default 1)
            max_score: int (default 100)
            min_mcap: float (default 0)
            max_mcap: float (default 999999999999)
            sector: str (default all)
            from_date: str YYYY-MM-DD (earnings date floor)
            to_date: str YYYY-MM-DD (earnings date ceiling)
            sort: str column name (default composite_score)
            order: asc|desc (default desc)
        """
        min_score = int(request.args.get("min_score", 1))
        max_score = int(request.args.get("max_score", 100))
        min_mcap = float(request.args.get("min_mcap", 0))
        max_mcap = float(request.args.get("max_mcap", 999_999_999_999))
        sector = request.args.get("sector", "")
        from_date = request.args.get("from_date", "")
        to_date = request.args.get("to_date", "")
        sort_col = request.args.get("sort", "composite_score")
        order = request.args.get("order", "desc")

        allowed_sorts = {
            "composite_score", "reddit_score", "stocktwits_score",
            "twitter_score", "gtrends_score", "ticker", "earnings_date",
            "market_cap", "scored_at",
        }
        if sort_col not in allowed_sorts:
            sort_col = "composite_score"
        direction = "DESC" if order == "desc" else "ASC"

        conn = db._get_conn()
        query = """
            SELECT h.ticker, h.earnings_date, h.composite_score, h.scored_at,
                   h.reddit_score, h.stocktwits_score, h.twitter_score, h.gtrends_score,
                   h.reddit_mentions, h.stocktwits_mentions, h.twitter_mentions,
                   e.market_cap, e.sector
            FROM hype_scores h
            JOIN earnings e ON h.ticker = e.ticker AND h.earnings_date = e.earnings_date
            WHERE h.composite_score >= ? AND h.composite_score <= ?
        """
        params = [min_score, max_score]

        if min_mcap > 0:
            query += " AND (e.market_cap IS NULL OR e.market_cap >= ?)"
            params.append(min_mcap)
        if max_mcap < 999_999_999_999:
            query += " AND (e.market_cap IS NULL OR e.market_cap <= ?)"
            params.append(max_mcap)
        if sector:
            query += " AND e.sector = ?"
            params.append(sector)
        if from_date:
            query += " AND h.earnings_date >= ?"
            params.append(from_date)
        if to_date:
            query += " AND h.earnings_date <= ?"
            params.append(to_date)

        # Deduplicate: keep only the most recent score per ticker+earnings_date
        query = f"""
            SELECT * FROM ({query}) sub
            WHERE scored_at = (
                SELECT MAX(h2.scored_at) FROM hype_scores h2
                WHERE h2.ticker = sub.ticker AND h2.earnings_date = sub.earnings_date
            )
            ORDER BY {sort_col} {direction}
        """

        rows = conn.execute(query, params).fetchall()
        conn.close()

        return jsonify([dict(r) for r in rows])

    @app.route("/api/sectors")
    def api_sectors():
        """Return distinct sectors for the filter dropdown."""
        conn = db._get_conn()
        rows = conn.execute(
            "SELECT DISTINCT sector FROM earnings WHERE sector IS NOT NULL AND sector != '' ORDER BY sector"
        ).fetchall()
        conn.close()
        return jsonify([r["sector"] for r in rows])

    @app.route("/api/history/<ticker>")
    def api_history(ticker):
        """Return hype score history for a single ticker."""
        conn = db._get_conn()
        rows = conn.execute(
            """SELECT scored_at, composite_score, reddit_score, stocktwits_score,
                      twitter_score, gtrends_score, reddit_mentions,
                      stocktwits_mentions, twitter_mentions
               FROM hype_scores WHERE ticker = ? ORDER BY scored_at""",
            (ticker.upper(),),
        ).fetchall()
        conn.close()
        return jsonify([dict(r) for r in rows])

    @app.route("/api/export")
    def api_export():
        """Export a table as CSV."""
        table = request.args.get("table", "hype_scores")
        allowed = {"hype_scores", "earnings", "chain_snapshots"}
        if table not in allowed:
            return "Invalid table", 400
        csv_data = db.export_csv(table)
        return csv_data, 200, {"Content-Type": "text/csv", "Content-Disposition": f"attachment; filename={table}.csv"}

    return app
