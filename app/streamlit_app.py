"""The app: checked prices, a replay as it arrives, approvals and the agent's history.

streamlit run app/streamlit_app.py
"""

import re
import sys
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path

import altair as alt
import pandas as pd
import streamlit as st

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app import data
from ingest.prices import SCHEMA, connect

REFRESH_SECONDS = 5
IDLE_LIMIT = timedelta(minutes=15)  # Then stop refreshing, so the warehouse can suspend.

BLUE, MUTED, GRID = "#257de0", "#666666", "#e7e7e7"
MONEY = st.column_config.NumberColumn(format="NZ$%,.2f")
WHEN = st.column_config.DatetimeColumn(format="D MMM YYYY, HH:mm")

DECISIONS = {
    "hold": "Hold",
    "request_generator": "Request generator",
    "request_generator_and_refuel": "Request generator and refuel",
}
NEEDS_DBT = "Not built yet. Load some prices, then run `dbt build --project-dir dbt`."
NEEDS_REPORTS = "No weekly reports yet. Follow `docs/reports.md` to load and read them."
NEEDS_SETUP = "A table is missing. Run `sql/setup.sql` again in Snowflake. It keeps existing data."


@st.cache_resource(ttl="1h", show_spinner="Connecting to Snowflake")
def connection():
    return connect()


@contextmanager
def needs(message: str):
    """Show what to run when a section's tables are missing, and keep the rest of the page."""
    try:
        yield
    except data.NotReady as error:
        st.info(message, icon=":material/pending:")
        st.caption(f"Snowflake said: {plain(str(error))}")


def plain(text: str) -> str:
    """Show text exactly as written. Markdown would read two dollar signs as a formula."""
    return re.sub(r"([\\`*_{}\[\]()<>#+\-.!|$~:])", r"\\\1", text)


def money(value: float, digits: int = 0) -> str:
    return f"{'-' if value < 0 else ''}NZ\\${abs(value):,.{digits}f}"


def seconds(value: float) -> str:
    return f"{value:.0f} s" if value < 120 else f"{value / 60:.1f} min"


def replay_name(replay_id: str) -> str:
    """'2024-08-14_20261225T010203' becomes '14 August 2024, sent 25 Dec 14:02'."""
    day, sent = replay_id.split("_")
    sent_at = data.nz_time(pd.Series([pd.to_datetime(sent, format="%Y%m%dT%H%M%S")]))[0]
    return f"{pd.Timestamp(day):%d %B %Y}, sent {sent_at:%d %b %H:%M}"


# Overview


@st.cache_data(ttl="1h", show_spinner="Counting every price")
def cached_volume(_conn, last_loaded) -> pd.Series:
    """Counted again only after a new load, because it reads the whole table."""
    return data.volume(_conn)


@st.cache_data(ttl="1m", show_spinner="Looking for tables")
def readiness(_conn) -> list[tuple]:
    steps = [
        ("Daily prices", f"{SCHEMA}.DISPATCH_PRICES", "python -m ingest.prices"),
        ("Checked prices", f"{data.ANALYTICS}.INT_PRICES_CHECKED", "dbt build --project-dir dbt"),
        ("Weekly reports", f"{data.ANALYTICS}.FCT_REPORT_PASSAGES", "See docs/reports.md"),
        ("Replayed prices", f"{SCHEMA}.PRICE_EVENTS", "python -m ingest.replay"),
        ("Agent decisions", f"{data.AGENT}.DECISIONS", "python -m agent.loop"),
    ]
    return [(name, data.row_count(_conn, table), command) for name, table, command in steps]


def overview() -> None:
    conn = connection()
    st.title("Overview")
    st.write(
        "This project watches New Zealand wholesale electricity prices. When a price spikes, "
        "an agent decides whether a site should ask to run its backup diesel generator. "
        "Prices and reports are real. The sites, generators and tanks are simulated."
    )

    with needs(NEEDS_SETUP):
        load = data.last_load(conn)
        if not load["files"]:
            st.info("No prices loaded yet. Follow `docs/ingestion.md`.")
        else:
            volume = cached_volume(conn, load["loaded_at"])
            columns = st.columns([5, 4, 6, 6])
            columns[0].metric("Distinct prices", f"{volume['distinct_prices']:,}")
            columns[1].metric("Daily files", f"{load['files']:,}")
            columns[2].metric("Newest day of prices", f"{load['newest_day']:%d %b %Y}")
            columns[3].metric("Last refreshed", f"{load['loaded_at']:%d %b %H:%M}")
            if load["missing_files"]:
                st.caption(f"The source had no file for {load['missing_files']} days.")
            with st.expander("Row count query and result"):
                st.write("One row is one grid point at one publish time.")
                st.code(data.VOLUME_SQL, language="sql")
                st.dataframe(volume.to_frame().T, hide_index=True)

    st.subheader("Pipeline steps")
    steps = pd.DataFrame(
        [
            (name, "Ready" if rows else "Empty" if rows == 0 else "Not built", rows, command)
            for name, rows, command in readiness(conn)
        ],
        columns=["Step", "Status", "Rows", "Command that fills it"],
    ).astype({"Rows": "Int64"})
    st.dataframe(
        steps,
        hide_index=True,
        column_config={"Rows": st.column_config.NumberColumn(format="localized")},
    )

    st.subheader("Rejected records")
    with needs(NEEDS_DBT):
        rejected = data.rejected_prices(conn)
        if rejected.empty:
            st.write("Every record passed the checks.")
        else:
            st.dataframe(
                rejected.rename(
                    columns={"source": "Source", "rejection_reason": "Reason", "records": "Records"}
                ),
                hide_index=True,
                column_config={"Records": st.column_config.NumberColumn(format="localized")},
            )
        examples = data.rejected_events(conn)
        if not examples.empty:
            with st.expander("Rejected replay records, with their original values"):
                show_rejected(examples)


def show_rejected(rejected: pd.DataFrame) -> None:
    st.dataframe(
        rejected.drop(columns=["emitted_at"]).rename(
            columns={
                "rejection_reason": "Reason",
                "point_of_connection": "Grid point",
                "publish_datetime": "Published",
                "dollars_per_megawatt_hour": "Price as received",
                "replay_id": "Replay",
                "event_number": "Update",
            }
        ),
        hide_index=True,
    )


# Live prices

WINDOWS = {"Last 24 hours": 24, "Last 3 days": 72, "Last 7 days": 168}


@st.cache_data(ttl="5m", show_spinner="Reading the newest prices")
def cached_latest(_conn) -> pd.DataFrame:
    return data.latest_site_prices(_conn)


@st.cache_data(ttl="5m", show_spinner="Reading prices")
def cached_recent(_conn, grid_point: str, hours: int) -> pd.DataFrame:
    return data.recent_prices(_conn, grid_point, hours)


def live_prices() -> None:
    conn = connection()
    st.title("Live prices")
    st.write(
        "The newest checked dispatch prices at each site. The Authority publishes one file a day, "
        "so the newest prices are from the end of the last full day, not this minute."
    )
    if st.button("Refresh", icon=":material/refresh:"):
        cached_latest.clear()
        cached_recent.clear()

    with needs(NEEDS_DBT):
        latest = cached_latest(conn)
        if latest.empty:
            st.info("No checked prices yet. Load prices, then run `dbt build --project-dir dbt`.")
            return
        newest = latest["published_at"].max()
        st.caption(f"Newest price: {newest:%d %b %Y, %H:%M}.")
        with needs(NEEDS_SETUP):
            if data.unchecked_day(latest, data.last_load(conn)["newest_day"]):
                st.warning(
                    "A newer day is loaded but not checked yet. "
                    "Run `dbt build --project-dir dbt`, or let `price_daily` run it."
                )

        spiking = latest["price"] >= latest["spike_price"]
        above_diesel = latest["price"] > latest["diesel_cost_per_mwh"]
        highest = latest.loc[latest["price"].idxmax()]
        columns = st.columns(4)
        columns[0].metric("Newest price time", f"{newest:%d %b %H:%M}")
        columns[1].metric("Sites in a spike", f"{int(spiking.sum())} of {len(latest)}")
        columns[2].metric("Above diesel cost", f"{int(above_diesel.sum())} of {len(latest)}")
        columns[3].metric(
            "Highest price now", money(highest["price"], 2), highest["site_name"], delta_color="off"
        )

        left, right = st.columns(2)
        names = latest.set_index("site_id")["site_name"]
        site_id = left.selectbox("Site", names.index, format_func=names.get)
        window = right.selectbox("Period", list(WINDOWS))
        site = latest.set_index("site_id").loc[site_id]
        hours = WINDOWS[window]
        st.subheader(f"Price at {site['site_name']}")
        prices = cached_recent(conn, site["grid_point"], hours)
        st.altair_chart(price_chart(prices, site, by_day=hours > 24), width="stretch")

        st.subheader("All sites")
        st.dataframe(
            pd.DataFrame(
                {
                    "Site": latest["site_name"],
                    "Grid point": latest["grid_point"],
                    "Status": ["▲ Spike" if s else "Normal" for s in spiking],
                    "Price per MWh": latest["price"],
                    "Diesel cost per MWh": latest["diesel_cost_per_mwh"],
                    "Above diesel": above_diesel,
                    "Fuel hours left": latest["fuel_hours_available"],
                }
            ),
            hide_index=True,
            column_config={
                "Price per MWh": MONEY,
                "Diesel cost per MWh": MONEY,
                "Fuel hours left": st.column_config.NumberColumn(format="%.1f"),
            },
        )

        st.subheader("Spikes in this period")
        spikes = data.past_spikes(conn)
        spikes = spikes[spikes["started_at"] > newest - pd.Timedelta(hours=hours)]
        if spikes.empty:
            st.write("No spikes at these sites in this period.")
        else:
            st.dataframe(
                spikes[["site_name", "started_at", "duration_minutes", "peak_price"]].rename(
                    columns={
                        "site_name": "Site",
                        "started_at": "Started",
                        "duration_minutes": "Minutes",
                        "peak_price": "Peak price per MWh",
                    }
                ),
                hide_index=True,
                column_config={
                    "Started": WHEN,
                    "Minutes": st.column_config.NumberColumn(format="%.0f"),
                    "Peak price per MWh": MONEY,
                },
            )


# Live replay


def live() -> None:
    st.title("Live replay")
    st.write(
        "A past day's real prices, sent again as if they were arriving now. "
        "The sites and generators are simulated."
    )
    if st.session_state.pop("went_idle", False):
        st.session_state["follow"] = False
        st.info("Refreshing stopped, because no new price has arrived for a while.")
    st.session_state.setdefault("follow", True)
    follow = st.toggle(
        f"Refresh every {REFRESH_SECONDS} seconds",
        key="follow",
        help="Keeps your Snowflake warehouse running, so turn it off when you finish.",
    )
    st.fragment(live_view, run_every=REFRESH_SECONDS if follow else None)()


def watching_since() -> datetime:
    """When this page was last opened. A long gap between refreshes counts as reopening it."""
    now = datetime.now(UTC)
    last_look = st.session_state.get("last_look")
    if last_look is None or now - last_look > timedelta(seconds=30):
        st.session_state["watching_since"] = now
    return st.session_state["watching_since"]


def live_view() -> None:
    conn = connection()
    since = watching_since()
    with needs(NEEDS_DBT):
        replays = data.replays(conn)
        if not replays:
            st.info("No replay yet. Follow `docs/agent.md` to start one. It will appear here.")
        else:
            newest = "Newest replay"
            left, right = st.columns(2)
            choice = left.selectbox(
                "Replay",
                [newest, *replays],
                format_func=lambda r: r if r == newest else replay_name(r),
            )
            replay_id = replays[0] if choice == newest else choice
            sent = data.events(conn, replay_id)
            show_replay(conn, replay_id, sent, right)
            show_delay(conn, replay_id, sent, since)
            rejected = data.rejected_events(conn, replay_id)
            if not rejected.empty:
                st.subheader("Rejected records in this replay")
                show_rejected(rejected)
            since = max(since, sent["emitted_at"].max())
    st.session_state["last_look"] = datetime.now(UTC)
    if st.session_state["follow"] and datetime.now(UTC) - since > IDLE_LIMIT:
        st.session_state["went_idle"] = True
        del st.session_state["last_look"]  # Turning refresh back on starts a new wait.
        st.rerun()


def show_replay(conn, replay_id: str, sent: pd.DataFrame, site_picker) -> None:
    sites = data.live_sites(conn, replay_id)
    st.markdown(f"**Replay of {replay_name(replay_id)}**")
    if sites.empty:
        st.info(f"{len(sent)} updates sent. Waiting for dbt to check them.")
        return

    names = sites.set_index("site_id")["site_name"]
    site_id = site_picker.selectbox("Site", names.index, format_func=names.get)
    site = sites.set_index("site_id").loc[site_id]
    spiking = int(sites["is_spike"].astype(bool).sum())
    pending = data.pending_requests(conn)
    columns = st.columns(4)
    columns[0].metric("Price time in the replay", f"{sites['price_time'].max():%H:%M}")
    columns[1].metric("Updates shown", f"{int(sent['is_checked'].sum())} of {len(sent)} sent")
    columns[2].metric("Sites in a spike", f"{spiking} of {len(sites)}")
    columns[3].metric("Requests to review", len(pending))

    st.subheader(f"Price at {site['site_name']}")
    prices = data.live_prices(conn, replay_id, site["grid_point"])
    st.altair_chart(price_chart(prices, site), width="stretch")

    st.subheader("All sites")
    st.dataframe(
        pd.DataFrame(
            {
                "Site": sites["site_name"],
                "Status": ["▲ Spike" if s else "Normal" for s in sites["is_spike"]],
                "Price per MWh": sites["price"],
                "Diesel cost per MWh": sites["diesel_cost_per_mwh"],
                "Minutes in spike": sites["spike_minutes"].where(sites["is_spike"].astype(bool)),
                "Fuel hours left": sites["fuel_hours_available"],
            }
        ),
        hide_index=True,
        column_config={
            "Price per MWh": MONEY,
            "Diesel cost per MWh": MONEY,
            "Minutes in spike": st.column_config.NumberColumn(format="%.0f"),
            "Fuel hours left": st.column_config.NumberColumn(format="%.1f"),
        },
    )


def price_chart(prices: pd.DataFrame, site: pd.Series, *, by_day: bool = False) -> alt.LayerChart:
    axis_format, hover_format = ("%d %b %H:%M", "%d %b %H:%M") if by_day else ("%H:%M", "%H:%M:%S")
    x = alt.X(
        "published_at:T", title=None, axis=alt.Axis(format=axis_format, grid=False, tickCount=8)
    )
    y = alt.Y("price:Q", title="NZ$ per MWh", axis=alt.Axis(gridColor=GRID, domain=False))
    limits = pd.DataFrame(
        {
            "price": [site["spike_price"], site["diesel_cost_per_mwh"]],
            "label": [
                f"Spike price {site['spike_price']:,.0f}",
                f"Diesel cost {site['diesel_cost_per_mwh']:,.0f}",
            ],
        }
    )
    hover = alt.selection_point(
        nearest=True, on="pointerover", encodings=["x"], empty=False, clear="pointerout"
    )
    tooltip = [
        alt.Tooltip("published_at:T", title="Published", format=hover_format),
        alt.Tooltip("price:Q", title="NZ$ per MWh", format=",.2f"),
    ]
    line = alt.Chart(prices).encode(x=x, y=y)
    return alt.layer(
        alt.Chart(limits).mark_rule(color=MUTED, strokeWidth=1.5, strokeDash=[6, 4]).encode(y=y),
        # A price stands until the next one, so draw steps instead of slopes.
        line.mark_line(color=BLUE, strokeWidth=2, interpolate="step-after"),
        alt.Chart(limits)
        .mark_text(align="left", baseline="bottom", dx=4, dy=-3, color=MUTED, fontSize=12)
        .encode(x=alt.value(0), y=y, text="label:N"),
        # The newest price has no step after it yet, so mark where it is.
        alt.Chart(prices.tail(1))
        .mark_point(color=BLUE, filled=True, size=80, opacity=1, stroke="white", strokeWidth=2)
        .encode(x=x, y=y),
        line.mark_rule(color=MUTED)
        .encode(opacity=alt.condition(hover, alt.value(0.5), alt.value(0)), tooltip=tooltip)
        .add_params(hover),
        line.mark_point(color=BLUE, filled=True, size=80, stroke="white", strokeWidth=2).encode(
            opacity=alt.condition(hover, alt.value(1), alt.value(0)), tooltip=tooltip
        ),
    ).properties(height=320)


def show_delay(conn, replay_id: str, sent: pd.DataFrame, since: datetime) -> None:
    """Time each update once it is on the page, then show how the delays compare to the target."""
    st.subheader("Delay from sending to showing")
    with needs(NEEDS_SETUP):
        seen = data.views(conn, replay_id)
        new = data.newly_shown(sent, seen, since)
        if not new.empty:
            data.record_views(conn, replay_id, new, datetime.now(UTC))
            seen = data.views(conn, replay_id)
        summary = data.delay_summary(sent, seen, since, datetime.now(UTC))
        minutes = int(data.DELAY_TARGET.total_seconds() / 60)
        st.write(
            f"Target: {data.TARGET_SHARE:.0%} of updates on this page within {minutes} minutes."
        )
        if summary is None:
            st.write("Nothing timed. Only updates sent while this page is open can be timed.")
            return
        met = summary["share"] >= data.TARGET_SHARE
        columns = st.columns(4)
        columns[0].metric("Target", "✓ Met" if met else "✗ Missed")
        columns[1].metric(f"Within {minutes} minutes", f"{summary['share']:.0%}")
        if summary["median"] is not None:
            columns[2].metric("Typical delay (median)", seconds(summary["median"]))
            columns[3].metric("Longest delay", seconds(summary["longest"]))
        overdue = f" {summary['overdue']} are overdue." if summary["overdue"] else ""
        st.caption(f"{summary['timed']} updates timed while this page was open.{overdue}")
        with st.expander("Delay for each update"):
            st.dataframe(
                pd.DataFrame(
                    {
                        "Update": seen["event_number"],
                        "Sent": data.nz_time(seen["emitted_at"]),
                        "Shown": data.nz_time(seen["seen_at"]),
                        "Delay in seconds": (
                            seen["seen_at"] - seen["emitted_at"]
                        ).dt.total_seconds(),
                    }
                ),
                hide_index=True,
                column_config={
                    "Sent": st.column_config.DatetimeColumn(format="HH:mm:ss"),
                    "Shown": st.column_config.DatetimeColumn(format="HH:mm:ss"),
                    "Delay in seconds": st.column_config.NumberColumn(format="%.1f"),
                },
            )


# Approvals


def approvals() -> None:
    conn = connection()
    st.title("Approvals")
    st.write(
        "The agent can only ask. A person decides here. Approving does not start any equipment."
    )
    if message := st.session_state.pop("review_message", None):
        st.success(message)
    with needs(NEEDS_DBT):
        pending = data.pending_requests(conn)
        st.button("Look for new requests", icon=":material/refresh:")
        if pending.empty:
            st.info("No requests are waiting.")
            return
        reviewer = st.text_input("Your name", key="reviewer", help="Saved with each answer.")
        for request in pending.itertuples():
            show_request(conn, request, reviewer.strip())


def show_request(conn, request, reviewer: str) -> None:
    with st.container(border=True):
        st.subheader(request.site_name)
        columns = st.columns(3)
        columns[0].metric(
            "Estimated saving per hour", money(request.estimated_saving_per_hour).replace("\\", "")
        )
        columns[1].metric("Fuel hours left", f"{request.fuel_hours_available:.1f}")
        refuel = "None" if pd.isna(request.refuel_litres) else f"{request.refuel_litres:,.0f} L"
        columns[2].metric("Refuel task", refuel)
        st.write(plain(request.reason))
        st.caption(
            f"Price at {request.price_time:%H:%M} on {request.price_time:%d %b %Y} (replay). "
            f"Asked {request.created_at:%d %b, %H:%M}."
        )
        if request.latest_price <= request.diesel_cost_per_mwh:
            st.warning(
                f"The price has since fallen to {money(request.latest_price)} per MWh, "
                f"below the diesel cost of {money(request.diesel_cost_per_mwh)}. "
                "Running the generator would lose money.",
                icon=":material/warning:",
            )
        approve, reject, _ = st.columns([1, 1, 4])
        for column, label, approved in ((approve, "Approve", True), (reject, "Reject", False)):
            column.button(
                label,
                key=f"{label}_{request.request_id}",
                type="primary" if approved else "secondary",
                disabled=not reviewer,
                on_click=answer,
                args=(conn, request, approved, reviewer),
            )
        if not reviewer:
            st.caption("Enter your name above to answer.")


def answer(conn, request, approved: bool, reviewer: str) -> None:
    saved = data.review_request(conn, request.request_id, approve=approved, reviewer=reviewer)
    done = "approved" if approved else "rejected"
    st.session_state["review_message"] = (
        f"{request.site_name}: {done}." if saved else f"{request.site_name} was already answered."
    )


# Agent history


def history() -> None:
    conn = connection()
    st.title("Agent history")
    st.write("Every decision the agent made, including decisions to do nothing.")
    with needs(NEEDS_DBT):
        decisions = data.decisions(conn)
        if decisions.empty:
            st.info("No decisions yet. Follow `docs/agent.md` to run the agent on a replay.")
            return
        columns = st.columns(4)
        columns[0].metric("Decisions", len(decisions))
        columns[1].metric("Generator requests", int(decisions["status"].notna().sum()))
        columns[2].metric("Approved", int((decisions["status"] == "APPROVED").sum()))
        columns[3].metric("Refuel tasks", int(decisions["refuel_litres"].notna().sum()))

        st.caption("Tick a row to see its evidence.")
        picked = st.dataframe(
            pd.DataFrame(
                {
                    "Decided": decisions["created_at"],
                    "Site": decisions["site_name"],
                    "Price time": decisions["price_time"],
                    "Decision": decisions["decision"].map(DECISIONS),
                    "Decided by": decisions["decided_by"].map(
                        {"rules": "Fixed rules", "model": "Language model"}
                    ),
                    "Review": decisions["status"].fillna("").str.capitalize(),
                }
            ),
            hide_index=True,
            column_config={
                "Decided": st.column_config.DatetimeColumn(format="D MMM, HH:mm"),
                "Price time": WHEN,
            },
            on_select="rerun",
            selection_mode="single-row",
        ).selection.rows
        show_decision(decisions.iloc[picked[0] if picked else 0])


def show_decision(decision: pd.Series) -> None:
    evidence = decision["evidence"]
    with st.container(border=True):
        st.subheader(f"{DECISIONS[decision['decision']]}: {decision['site_name']}")
        st.markdown(f"**Reason.** {plain(decision['reason'])}")
        st.markdown(f"**Outcome.** {plain(decision['outcome'])}")
        if pd.notna(decision["reviewed_by"]):
            st.markdown(
                f"**Review.** {decision['status'].capitalize()} by "
                f"{plain(decision['reviewed_by'])}, {decision['reviewed_at']:%d %b %Y at %H:%M}"
            )
        st.markdown("**Evidence at the time**")
        columns = st.columns(4)
        columns[0].metric("Price per MWh", f"NZ${evidence['price']:,.0f}")
        columns[1].metric("Diesel cost per MWh", f"NZ${evidence['diesel_cost_per_mwh']:,.0f}")
        columns[2].metric("Minutes in spike", f"{evidence['spike_minutes']:.0f}")
        columns[3].metric("Fuel hours left", f"{evidence['fuel_hours_available']:.1f}")
        where = "both islands" if evidence["is_national"] else "part of the country only"
        st.write(f"Prices were high in {where}.")
        for passage in evidence["passages"]:
            cited = "cited" if passage["passage_id"] in evidence["cited"] else "read, not cited"
            link = f"{passage['source_url']}#page={passage['page']}"
            st.markdown(
                f"- [Weekly report, page {passage['page']}]({link}), "
                f"available {passage['available_at'][:10]} UTC ({cited})"
            )
        if not evidence["passages"]:
            st.write("No report was read for this decision.")


# Past spikes and reports


def past() -> None:
    conn = connection()
    st.title("Past spikes")
    with needs(NEEDS_DBT):
        spikes = data.past_spikes(conn)
        if spikes.empty:
            st.info("No spikes in the prices loaded so far.")
        else:
            show_past_spikes(spikes)

    st.subheader("Weekly market reports")
    with needs(NEEDS_REPORTS):
        reports = data.report_facts(conn)
        st.write(
            "Read from the Electricity Authority's weekly PDFs. The agent uses the same reports."
        )
        st.dataframe(
            pd.DataFrame(
                {
                    "Week": reports["report_week"],
                    "Available": reports["available_at"],
                    "Hydro storage, % of average": reports["hydro_storage_pct_of_average"],
                    "Average price per MWh": reports["average_price"],
                    "Check": reports["rejection_reason"].fillna("Passed"),
                    "Report": reports["source_url"],
                }
            ),
            hide_index=True,
            column_config={
                "Available": WHEN,
                "Average price per MWh": MONEY,
                "Report": st.column_config.LinkColumn(display_text="Open PDF"),
            },
        )


def show_past_spikes(spikes: pd.DataFrame) -> None:
    site = st.selectbox("Site", sorted(spikes["site_name"].unique()))
    chosen = spikes[spikes["site_name"] == site]
    columns = st.columns(3)
    columns[0].metric("Spikes", f"{len(chosen):,}")
    columns[1].metric("Hours in a spike", f"{chosen['duration_minutes'].sum() / 60:,.1f}")
    columns[2].metric("Highest price per MWh", f"NZ${chosen['peak_price'].max():,.0f}")

    by_day = spikes["started_at"].max() - spikes["started_at"].min() <= timedelta(days=62)
    unit = "day" if by_day else "month"
    st.subheader(f"Hours in a spike, by {unit} the spike started")
    st.altair_chart(hours_chart(chosen, by_day), width="stretch")

    st.subheader("Every spike")
    st.write(
        "The saving is hindsight: grid price minus diesel cost for the whole spike, "
        "without checking that the fuel would last. A minus means diesel cost more."
    )
    st.dataframe(
        pd.DataFrame(
            {
                "Started": chosen["started_at"],
                "Minutes": chosen["duration_minutes"],
                "Peak price per MWh": chosen["peak_price"],
                "Average price per MWh": chosen["average_price"],
                "Where": ["National" if n else "Local" for n in chosen["is_national"]],
                "Saving from running diesel": chosen["net_saving"],
            }
        ),
        hide_index=True,
        column_config={
            "Started": WHEN,
            "Minutes": st.column_config.NumberColumn(format="%.0f"),
            "Peak price per MWh": MONEY,
            "Average price per MWh": MONEY,
            "Saving from running diesel": MONEY,
        },
    )


def hours_chart(spikes: pd.DataFrame, by_day: bool) -> alt.Chart:
    period = spikes["started_at"].dt.to_period("D" if by_day else "M").dt.start_time
    hours = (spikes["duration_minutes"] / 60).groupby(period).sum().rename("hours").reset_index()
    unit, label = ("yearmonthdate", "%-d %b") if by_day else ("yearmonth", "%b %Y")
    return (
        alt.Chart(hours)
        .mark_bar(color=BLUE, cornerRadiusEnd=4, size=14 if by_day else 18)
        .encode(
            x=alt.X(f"{unit}(started_at):T", title=None, axis=alt.Axis(format=label, grid=False)),
            y=alt.Y("hours:Q", title="Hours", axis=alt.Axis(gridColor=GRID, domain=False)),
            tooltip=[
                alt.Tooltip(f"{unit}(started_at):T", title="Started", format=label),
                alt.Tooltip("hours:Q", title="Hours", format=".1f"),
            ],
        )
        .properties(height=280)
    )


@st.cache_data(ttl="1m", show_spinner=False)
def last_refreshed(_conn) -> str:
    try:
        load = data.last_load(_conn)
    except data.NotReady:
        return "Prices have not been set up yet."
    if not load["files"]:
        return "No prices loaded yet."
    return f"Daily prices last refreshed {load['loaded_at']:%d %b %Y, %H:%M}."


st.set_page_config(page_title="Electricity price spikes", page_icon="⚡", layout="wide")
page = st.navigation(
    [
        st.Page(overview, title="Overview", icon=":material/home:", default=True),
        st.Page(live_prices, title="Live prices", icon=":material/bolt:"),
        st.Page(live, title="Live replay", icon=":material/show_chart:"),
        st.Page(approvals, title="Approvals", icon=":material/task_alt:"),
        st.Page(history, title="Agent history", icon=":material/history:"),
        st.Page(past, title="Past spikes", icon=":material/bar_chart:"),
    ]
)
st.sidebar.caption(last_refreshed(connection()))
st.sidebar.caption("All times are New Zealand time.")
page.run()
