"""Johanna Academy: a structured course with lessons, key points and graded quizzes.

The curriculum is static, versioned content shipped with the application (no external service).
Quiz answers are graded on the server; the correct answers are never sent to the browser before
an attempt. A lesson counts as completed at ``PASS_MARK`` or better; modules unlock in order so
the course is followed as a sequence (earlier modules stay open for review).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

CURRICULUM_VERSION = "2026.12.1"
PASS_MARK = 80  # percent


@dataclass(frozen=True)
class Question:
    prompt: str
    choices: tuple[str, ...]
    answer: int
    explanation: str


@dataclass(frozen=True)
class Lesson:
    id: str
    title: str
    minutes: int
    sections: tuple[tuple[str, str], ...]
    key_points: tuple[str, ...]
    quiz: tuple[Question, ...]
    practice: str = ""


@dataclass(frozen=True)
class Module:
    id: str
    title: str
    summary: str
    lessons: tuple[Lesson, ...] = field(default_factory=tuple)


Q = Question
L = Lesson

MODULES: tuple[Module, ...] = (
    Module(
        "foundations",
        "Market foundations",
        "How currency pairs are quoted, what moves them and what a trade really costs.",
        (
            L(
                "pairs-and-pips",
                "Currency pairs, pips and quotes",
                8,
                (
                    (
                        "Base and quote",
                        "A pair such as EURUSD prices one unit of the base currency (EUR) in the "
                        "quote currency (USD). Buying the pair means buying the base and selling "
                        "the quote. Every price has two sides: the bid (where you can sell) and "
                        "the ask (where you can buy).",
                    ),
                    (
                        "Points and pips",
                        "A point is the smallest price step the broker quotes (the symbol's tick "
                        "size). For most pairs quoted to five decimals a pip is 0.0001, which is "
                        "ten points; for JPY pairs quoted to three decimals a pip is 0.01. "
                        "Johanna reads the tick size from MT5 for every symbol instead of "
                        "assuming it.",
                    ),
                    (
                        "What a move is worth",
                        "The money value of a one-tick move per lot is the tick value. It depends "
                        "on the symbol, the contract size and the account currency, so it is "
                        "different on a USD, a cent (USC) or a ZAR account. Johanna only uses tick "
                        "values that MT5 reports and verifies; when one is missing the position "
                        "size cannot be calculated and the answer is NO_TRADE.",
                    ),
                ),
                (
                    "Bid is where you sell, ask is where you buy.",
                    "Tick size and tick value come from the broker, per symbol and account.",
                    "Missing specifications mean no size can be calculated: NO_TRADE.",
                ),
                (
                    Q(
                        "You buy EURUSD. Which currency are you buying?",
                        ("USD", "EUR", "Both equally", "Neither: it is a CFD on gold"),
                        1,
                        "Buying a pair buys the base currency (the first one) and sells the quote.",
                    ),
                    Q(
                        "Where does Johanna get a symbol's tick value?",
                        (
                            "A fixed table in the code",
                            "The broker's MT5 specification for that symbol and account",
                            "An online average",
                            "It assumes 1 per point",
                        ),
                        1,
                        "Tick values depend on the account currency and contract; only verified "
                        "broker values are used.",
                    ),
                    Q(
                        "On a pair quoted to 3 decimals (USDJPY), one pip is usually:",
                        ("0.0001", "0.001", "0.01", "1.0"),
                        2,
                        "JPY pairs are quoted to 2 or 3 decimals; a pip is 0.01.",
                    ),
                ),
                "Open Markets and compare the bid/ask of EURUSD and USDJPY; note the digits.",
            ),
            L(
                "costs",
                "Spread, commission and swap",
                7,
                (
                    (
                        "The spread",
                        "The spread is the distance between bid and ask. You pay it on every "
                        "round trip, and it widens around news and at session changes. A setup "
                        "with a small target can be unprofitable once the spread is counted.",
                    ),
                    (
                        "Commission and swap",
                        "Some accounts charge a commission per lot per side; Standard accounts "
                        "usually build the cost into the spread. Positions held past the daily "
                        "rollover pay or earn swap, which depends on direction and day of week.",
                    ),
                    (
                        "Net reward-to-risk",
                        "Johanna compares the target and the stop after costs (net reward-to-"
                        "risk). Without verified cost terms for the account it cannot know the "
                        "net figure, so it does not size a trade. This is deliberate: an unknown "
                        "cost is never treated as zero.",
                    ),
                ),
                (
                    "Costs are paid on every trade; small targets suffer most.",
                    "An unknown cost is never assumed to be zero.",
                    "Johanna ranks setups by net (after-cost) reward-to-risk.",
                ),
                (
                    Q(
                        "When is the spread typically widest?",
                        (
                            "In the middle of the London session",
                            "Around high-impact news and session rollovers",
                            "Always the same",
                            "Only on Fridays",
                        ),
                        1,
                        "Liquidity thins and uncertainty rises around news and rollovers.",
                    ),
                    Q(
                        "Cost terms for the account are not verified. What does Johanna do?",
                        (
                            "Assumes zero cost",
                            "Uses an average from another broker",
                            "Does not size the trade (fails closed)",
                            "Doubles the stop",
                        ),
                        2,
                        "Missing critical inputs always fail closed to NO_TRADE.",
                    ),
                    Q(
                        "Swap is charged or credited when…",
                        (
                            "A position is held past the daily rollover",
                            "A position is opened",
                            "The stop is moved",
                            "The account is funded",
                        ),
                        0,
                        "Swap is the overnight financing applied at rollover.",
                    ),
                ),
            ),
            L(
                "sessions",
                "Sessions and liquidity",
                6,
                (
                    (
                        "Three main sessions",
                        "Forex trades around the clock in overlapping sessions: Asia (Tokyo), "
                        "London and New York. Liquidity and volatility are highest in the London "
                        "session and the London-New York overlap.",
                    ),
                    (
                        "Why it matters",
                        "Breakouts that start in a thin session fail more often; ranges are more "
                        "common in Asia for EUR and GBP pairs. Johanna's Edge page breaks your "
                        "results down by session so you can see where you actually perform.",
                    ),
                ),
                (
                    "Liquidity peaks in London and the London-New York overlap.",
                    "Review your results by session on the Edge page.",
                ),
                (
                    Q(
                        "Which period usually has the most liquidity for EURUSD?",
                        (
                            "Late Asia",
                            "The London-New York overlap",
                            "Saturday",
                            "Just after the New York close",
                        ),
                        1,
                        "Both major centres are open, so volume and participation peak.",
                    ),
                    Q(
                        "Where can you see your own results by session?",
                        ("Academy", "Edge", "Sanctuary", "Profile"),
                        1,
                        "Edge groups closed trades by session, weekday, symbol and strategy.",
                    ),
                ),
            ),
        ),
    ),
    Module(
        "risk",
        "Risk and position sizing",
        "Risk a fixed fraction, think in R, and let the stop decide the size.",
        (
            L(
                "risk-per-trade",
                "Risk per trade and the stop",
                9,
                (
                    (
                        "Fixed-fraction risk",
                        "Decide how much of the account you can lose if the stop is hit, for "
                        "example 0.5% or 1%. The stop is placed where the trade idea is wrong; "
                        "the position size is whatever makes that distance cost your fraction.",
                    ),
                    (
                        "Size from the stop",
                        "Size = money at risk / (stop distance in ticks x tick value per lot). "
                        "The result is rounded down to the broker's volume step and checked "
                        "against the minimum and maximum volume. If rounding down gives less "
                        "than the minimum, the trade is too small to take at that risk.",
                    ),
                    (
                        "Account currency",
                        "Money at risk is in the account currency: USC on a cent account, ZAR on "
                        "a rand account. Johanna sizes in the account's own currency using the "
                        "broker's tick value, so no conversion multiplier is ever guessed.",
                    ),
                ),
                (
                    "The stop goes where the idea is invalid; size follows from it.",
                    "Round volume down to the broker's step; never up.",
                    "Risk is measured in the account's own currency.",
                ),
                (
                    Q(
                        "Your stop must be wider than usual. To keep the same risk you should:",
                        (
                            "Keep the size",
                            "Increase the size",
                            "Reduce the size",
                            "Remove the stop",
                        ),
                        2,
                        "A wider stop costs more per lot, so fewer lots keep the risk constant.",
                    ),
                    Q(
                        "A calculated volume is 0.037 and the step is 0.01. The volume is:",
                        ("0.04", "0.03", "0.037", "0.05"),
                        1,
                        "Volume is rounded down to the step so risk never exceeds the limit.",
                    ),
                    Q(
                        "On a cent (USC) account, the money at risk is expressed in:",
                        ("USD", "USC (US cents)", "EUR", "Whatever the chart shows"),
                        1,
                        "Risk is computed in the account currency reported by MT5.",
                    ),
                ),
                "Open Positions & Account and check the account currency and margin level.",
            ),
            L(
                "r-multiples",
                "Thinking in R",
                6,
                (
                    (
                        "What R is",
                        "R is the amount you planned to risk on a trade. A trade that makes twice "
                        "its risk is +2R; one stopped out is -1R. R makes results comparable "
                        "across account sizes and currencies.",
                    ),
                    (
                        "Expectancy",
                        "Expectancy is the average R per trade. A 40% win rate with +2.5R winners "
                        "and -1R losers has an expectancy of 0.4 x 2.5 - 0.6 x 1 = +0.4R. "
                        "Johanna's Performance and Edge pages report results in R and in "
                        "percent of the account, never only in money.",
                    ),
                ),
                (
                    "R = planned risk; results in R compare across accounts.",
                    "Expectancy = average R per trade.",
                ),
                (
                    Q(
                        "Risk 50 USC, close with +125 USC. The result is:",
                        ("+1.25R", "+2.5R", "+125R", "+0.4R"),
                        1,
                        "125 / 50 = 2.5 times the planned risk.",
                    ),
                    Q(
                        "Win rate 50%, average win +1R, average loss -1R. Expectancy before "
                        "costs is:",
                        ("+0.5R", "0R", "-1R", "+1R"),
                        1,
                        "0.5 x 1 - 0.5 x 1 = 0; costs then make it negative.",
                    ),
                ),
            ),
            L(
                "drawdown",
                "Drawdown and guardrails",
                7,
                (
                    (
                        "Losing streaks happen",
                        "Even a positive-expectancy method produces runs of losses. At 1% risk "
                        "per trade, ten losses in a row cost about 9.6% of the account; at 5% "
                        "they cost about 40%. Small risk keeps you in the game.",
                    ),
                    (
                        "Guardrails",
                        "Daily loss limits, maximum open positions and session restrictions stop "
                        "a bad day becoming a bad month. In Johanna these are enforced by the "
                        "Risk Engine before any proposal is approved; the Guardrails page shows "
                        "which are enforced and which are only saved preferences.",
                    ),
                ),
                (
                    "Small fixed risk survives losing streaks.",
                    "Guardrails are enforced by the Risk Engine, not by willpower.",
                ),
                (
                    Q(
                        "Why do guardrails matter even with a good strategy?",
                        (
                            "They increase the win rate",
                            "Losing streaks happen; limits cap the damage",
                            "They remove the need for a stop",
                            "They are only for beginners",
                        ),
                        1,
                        "Variance produces streaks; limits keep drawdown survivable.",
                    ),
                    Q(
                        "Who enforces Johanna's guardrails?",
                        ("The browser", "The Risk Engine on the server", "The broker", "Nobody"),
                        1,
                        "Every proposal passes the Risk Engine; the browser decides nothing.",
                    ),
                ),
            ),
        ),
    ),
    Module(
        "analysis",
        "Reading the market",
        "Structure, volatility and the four setup families Johanna evaluates.",
        (
            L(
                "structure",
                "Trend, range and structure",
                8,
                (
                    (
                        "Swings",
                        "Markets move in swings. Higher highs and higher lows describe an uptrend; "
                        "lower highs and lower lows a downtrend; overlapping swings a range.",
                    ),
                    (
                        "Volatility",
                        "Average True Range (ATR) measures typical movement. Stops tighter than "
                        "normal noise get hit by chance; Johanna sizes stops and targets in "
                        "relation to ATR and refuses setups when volatility data is missing.",
                    ),
                    (
                        "Higher timeframes",
                        "A setup on M15 that fights the H1 or H4 structure has lower odds. "
                        "Johanna checks multi-timeframe context before classifying a setup.",
                    ),
                ),
                (
                    "Read swings: trend or range.",
                    "Use ATR to keep stops outside normal noise.",
                    "Check higher-timeframe context.",
                ),
                (
                    Q(
                        "Higher highs and higher lows describe:",
                        ("A downtrend", "A range", "An uptrend", "A gap"),
                        2,
                        "Rising swing points define an uptrend.",
                    ),
                    Q(
                        "A stop much tighter than the ATR is likely to:",
                        (
                            "Never be hit",
                            "Be hit by ordinary noise",
                            "Increase the target",
                            "Reduce the spread",
                        ),
                        1,
                        "Normal movement reaches it often even if the idea is right.",
                    ),
                ),
                "Open Charts on H1 and M15 for the same pair and mark the last two swings.",
            ),
            L(
                "setups",
                "The four setup families",
                9,
                (
                    (
                        "Trend continuation",
                        "Enter in the direction of an established trend after a pullback holds "
                        "structure. Works best in liquid sessions with a clear higher timeframe.",
                    ),
                    (
                        "Breakout",
                        "Enter when price leaves a well-defined range with momentum. Many "
                        "breakouts fail; confirmation and session matter.",
                    ),
                    (
                        "Range reversal",
                        "Fade the edge of an established range with the stop beyond it. Fails "
                        "when the range breaks.",
                    ),
                    (
                        "Liquidity sweep",
                        "Price briefly takes out an obvious high or low, then reverses. The stop "
                        "goes beyond the sweep extreme.",
                    ),
                ),
                (
                    "Each family has conditions where it works and where it fails.",
                    "Johanna's coordinator compares families and presents only the best eligible.",
                ),
                (
                    Q(
                        "Fading the top of an established range is a:",
                        ("Breakout", "Range reversal", "Trend continuation", "Swap trade"),
                        1,
                        "Range reversal trades back from the range edge.",
                    ),
                    Q(
                        "A liquidity sweep's stop is usually placed:",
                        (
                            "At the entry",
                            "Beyond the sweep extreme",
                            "At the opposite range edge",
                            "There is no stop",
                        ),
                        1,
                        "If price goes beyond the sweep extreme the idea is invalid.",
                    ),
                ),
            ),
        ),
    ),
    Module(
        "news",
        "News and event risk",
        "Why scheduled events matter and how Johanna treats them.",
        (
            L(
                "calendar",
                "The economic calendar",
                6,
                (
                    (
                        "Scheduled events",
                        "Interest-rate decisions, inflation and employment data move currencies "
                        "sharply. Impact ratings (low, medium, high) estimate how much.",
                    ),
                    (
                        "Event windows",
                        "Spreads widen and price can gap through stops around high-impact "
                        "releases. Johanna's News page shows upcoming events for the currencies "
                        "of your instruments, and the decision cycle marks setups that fall "
                        "inside an event window. If the calendar is stale, that is shown too.",
                    ),
                ),
                (
                    "High-impact events can gap price through stops.",
                    "Check the News page for your instruments' currencies.",
                ),
                (
                    Q(
                        "Which release usually has the highest impact on a currency?",
                        (
                            "A central bank rate decision",
                            "A minor regional survey",
                            "A holiday notice",
                            "A broker newsletter",
                        ),
                        0,
                        "Rate decisions reprice the currency directly.",
                    ),
                    Q(
                        "The calendar snapshot is stale. What should you assume?",
                        (
                            "No events are coming",
                            "Event risk is unknown; check another source before trading",
                            "All events were cancelled",
                            "Spreads are fixed",
                        ),
                        1,
                        "Missing information is never treated as 'safe'.",
                    ),
                ),
            ),
        ),
    ),
    Module(
        "psychology",
        "Discipline and process",
        "Plans, journals and routines that keep decisions consistent.",
        (
            L(
                "plan-first",
                "Plan the trade, trade the plan",
                6,
                (
                    (
                        "Write it down",
                        "Before entry, write the setup, entry condition, stop, target, size and "
                        "what would make you skip it. Notebook trade plans link to opportunities "
                        "and logbook trades, so you can later compare the plan with what happened.",
                    ),
                    (
                        "Review",
                        "After the trade, record what went to plan and what did not. Reviews "
                        "turn outcomes into lessons; Johanna Intelligence can summarise your "
                        "journal evidence but never invents it.",
                    ),
                ),
                (
                    "Plan before entry; review after exit.",
                    "Link plans to trades so the comparison is automatic.",
                ),
                (
                    Q(
                        "What should a trade plan include before entry?",
                        (
                            "Only the symbol",
                            "Setup, entry condition, stop, target and size",
                            "A prediction of the close",
                            "Nothing; plans slow you down",
                        ),
                        1,
                        "A complete plan lets you judge execution against intent.",
                    ),
                    Q(
                        "Why link a notebook plan to the logbook trade?",
                        (
                            "It is required by the broker",
                            "To compare the plan with the outcome",
                            "To raise the win rate automatically",
                            "To hide losing trades",
                        ),
                        1,
                        "Linked records make plan-versus-outcome review possible.",
                    ),
                ),
                "Create a trade plan in Notebook for the next opportunity you are watching.",
            ),
            L(
                "routine",
                "Routines and tilt",
                5,
                (
                    (
                        "Pre-session routine",
                        "A short checklist (sleep, news check, levels marked, risk set) makes "
                        "good decisions the default. Sanctuary keeps your routine and a daily "
                        "check-in.",
                    ),
                    (
                        "Tilt",
                        "After losses, the urge to win it back leads to oversized or unplanned "
                        "trades. Stopping for the day after a set number of losses, or "
                        "engaging the emergency stop when unsure, is a professional decision.",
                    ),
                ),
                (
                    "A routine makes good decisions the default.",
                    "Stopping after losses is a skill, not a failure.",
                ),
                (
                    Q(
                        "After three quick losses you feel the urge to double size. You should:",
                        (
                            "Double size to recover",
                            "Stop, step away and review",
                            "Remove stops",
                            "Switch to a new strategy immediately",
                        ),
                        1,
                        "Revenge trading turns a normal loss streak into real damage.",
                    ),
                    Q(
                        "What is Sanctuary for?",
                        (
                            "Placing orders",
                            "Routines, daily check-ins and reflection",
                            "Changing broker settings",
                            "Downloading market data",
                        ),
                        1,
                        "Sanctuary supports discipline and reflection.",
                    ),
                ),
            ),
        ),
    ),
    Module(
        "johanna",
        "Working with Johanna",
        "Operating modes, readiness and what the agent may and may not do.",
        (
            L(
                "modes",
                "Manual, Assisted and Autonomous",
                7,
                (
                    (
                        "Same application, different agent permissions",
                        "Every feature is available in every mode. The mode only decides what "
                        "the agent may do on its own: nothing (Manual), monitor and prepare "
                        "plans for your approval (Assisted), or act within every restriction "
                        "(Autonomous).",
                    ),
                    (
                        "Readiness and the emergency stop",
                        "Autonomous needs a fresh readiness check for the current account. "
                        "Lowering the mode or engaging the emergency stop takes effect at once, "
                        "withdraws pending plans and reports open positions; nothing is closed "
                        "silently.",
                    ),
                    (
                        "Execution is disabled",
                        "In this version every submission is refused at the execution boundary. "
                        "Enabling real execution is a separate, authorised change.",
                    ),
                ),
                (
                    "The mode governs the agent, never your access.",
                    "Autonomous requires fresh readiness; lowering is always immediate.",
                    "Execution is disabled in this version.",
                ),
                (
                    Q(
                        "Switching to Manual mode…",
                        (
                            "Hides the Journal and Edge",
                            "Removes the agent's permission to act; all features stay available",
                            "Closes every open position",
                            "Deletes pending plans from history",
                        ),
                        1,
                        "Modes control the agent only; plans are withdrawn and kept in history.",
                    ),
                    Q(
                        "Before Autonomous can be enabled Johanna requires:",
                        (
                            "Nothing",
                            "A fresh readiness check for the current account",
                            "A browser restart",
                            "A deposit",
                        ),
                        1,
                        "Readiness older than 15 minutes, or made before a change, does not count.",
                    ),
                    Q(
                        "The emergency stop…",
                        (
                            "Can only be used by administrators",
                            "Stops the agent immediately and can be engaged by any user",
                            "Closes all positions at market",
                            "Changes the account currency",
                        ),
                        1,
                        "Anyone may stop the agent; only an administrator may release the stop.",
                    ),
                ),
            ),
        ),
    ),
)

_LESSONS: dict[str, tuple[Module, Lesson]] = {
    lesson.id: (module, lesson) for module in MODULES for lesson in module.lessons
}


def lesson(lesson_id: str) -> tuple[Module, Lesson] | None:
    return _LESSONS.get(lesson_id)


def _lesson_public(lesson_: Lesson, progress: dict[str, Any] | None) -> dict[str, Any]:
    return {
        "id": lesson_.id,
        "title": lesson_.title,
        "minutes": lesson_.minutes,
        "status": (progress or {}).get("status") or "NOT_STARTED",
        "score": (progress or {}).get("score"),
        "questions": len(lesson_.quiz),
    }


def catalogue(progress: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """The course outline with the user's progress (no lesson bodies, no answers)."""
    modules = []
    previous_complete = True
    total = done = 0
    for module in MODULES:
        lessons = [_lesson_public(item, progress.get(item.id)) for item in module.lessons]
        completed = sum(1 for item in lessons if item["status"] == "COMPLETED")
        total += len(lessons)
        done += completed
        modules.append(
            {
                "id": module.id,
                "title": module.title,
                "summary": module.summary,
                "lessons": lessons,
                "completed": completed,
                "unlocked": previous_complete,
            }
        )
        previous_complete = previous_complete and completed == len(lessons)
    next_lesson = next(
        (
            item["id"]
            for module in modules
            if module["unlocked"]
            for item in module["lessons"]
            if item["status"] != "COMPLETED"
        ),
        None,
    )
    return {
        "version": CURRICULUM_VERSION,
        "pass_mark": PASS_MARK,
        "modules": modules,
        "progress": {
            "completed": done,
            "total": total,
            "percent": round(100 * done / total) if total else 0,
        },
        "next_lesson": next_lesson,
    }


def unlocked(lesson_id: str, progress: dict[str, dict[str, Any]]) -> bool:
    for module in catalogue(progress)["modules"]:
        if any(item["id"] == lesson_id for item in module["lessons"]):
            return module["unlocked"]
    return False


def lesson_detail(lesson_id: str, progress: dict[str, dict[str, Any]]) -> dict[str, Any] | None:
    found = lesson(lesson_id)
    if found is None:
        return None
    module, item = found
    return {
        **_lesson_public(item, progress.get(item.id)),
        "module": {"id": module.id, "title": module.title},
        "sections": [{"heading": h, "body": b} for h, b in item.sections],
        "key_points": list(item.key_points),
        "practice": item.practice or None,
        "quiz": [{"prompt": q.prompt, "choices": list(q.choices)} for q in item.quiz],
        "unlocked": unlocked(lesson_id, progress),
    }


def grade(lesson_id: str, answers: Any) -> dict[str, Any]:
    """Grade an attempt: ``answers`` is a list of choice indexes, one per question."""
    found = lesson(lesson_id)
    if found is None:
        raise KeyError(lesson_id)
    _, item = found
    if not isinstance(answers, list) or len(answers) != len(item.quiz):
        raise ValueError(f"answers must be a list of {len(item.quiz)} choice indexes")
    results = []
    correct = 0
    for question, answer in zip(item.quiz, answers, strict=True):
        if not isinstance(answer, int) or isinstance(answer, bool):
            raise ValueError("every answer must be a choice index")
        if not 0 <= answer < len(question.choices):
            raise ValueError("answer index out of range")
        ok = answer == question.answer
        correct += ok
        results.append(
            {
                "correct": ok,
                "answer": question.answer,
                "explanation": question.explanation,
            }
        )
    score = round(100 * correct / len(item.quiz))
    return {
        "lesson_id": lesson_id,
        "score": score,
        "passed": score >= PASS_MARK,
        "correct": correct,
        "questions": len(item.quiz),
        "results": results,
    }
