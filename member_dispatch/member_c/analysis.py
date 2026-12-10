"""Summaries and figures for the frozen no-reassignment experiment."""
from collections import defaultdict
from statistics import mean


def summarize(rows):
    groups = defaultdict(list)
    for row in rows:
        for split in ("all", row["split"]):
            for family in ("all", row["instance_family"]):
                groups[split, family, row["duration"], "all"].append(row)
                if row["loss_affected"]:
                    groups[split, family, row["duration"], "loss_affected"].append(row)

    result = []
    for (split, family, duration, population), members in sorted(groups.items()):
        result.append({
            "split": split, "instance_family": family, "duration": duration, "population": population,
            "scenarios": len(members),
            "orders": sum(r["total_orders"] for r in members),
            "mean_on_time_rate": mean(r["on_time_rate"] for r in members),
            "late_orders": sum(r["late_stops"] for r in members),
            "unserved_orders": sum(r["unserved"] for r in members),
            "total_tardiness": sum(r["lateness_minutes"] for r in members),
            "depot_overtime_vehicles": sum(r["depot_overtime_vehicles"] for r in members),
            "total_depot_overtime": sum(r["total_depot_overtime"] for r in members),
            "total_distance": sum(r["distance"] for r in members),
            "fully_absorbed_scenarios": sum(r["fully_absorbed"] is True for r in members),
            "return_absorbed_scenarios": sum(r["return_delay_absorbed"] is True for r in members),
            "schedule_affected_scenarios": sum(r["schedule_affected"] is True for r in members),
            "loss_affected_scenarios": sum(r["loss_affected"] for r in members),
            "scenarios_with_late_orders": sum(r["late_stops"] > 0 for r in members),
            "scenarios_with_depot_overtime": sum(r["depot_overtime_vehicles"] > 0 for r in members),
            "logic_violations": sum(r["logic_violation_count"] for r in members),
        })
    return result


def plot_all(summary, representative, out):
    import matplotlib
    matplotlib.use("Agg")
    from matplotlib import pyplot as plt

    by_level = [r for r in summary if r["split"] == r["instance_family"] == r["population"] == "all"]
    x = [str(int(r["duration"])) for r in by_level]
    figures = (
        ("01_on_time_rate.png", "Mean on-time rate", "% of all 100 orders", [r["mean_on_time_rate"]*100 for r in by_level]),
        ("02_total_tardiness.png", "Total customer tardiness", "Solomon time units", [r["total_tardiness"] for r in by_level]),
        ("04_depot_overtime.png", "Vehicles returning after the depot deadline", "Vehicle-scenarios", [r["depot_overtime_vehicles"] for r in by_level]),
    )
    for name, title, y_label, values in figures:
        fig, ax = plt.subplots(figsize=(8, 4.6), layout="constrained")
        bars = ax.bar(x, values, color=["#8aa49f", "#337b9d", "#306283", "#20425b"])
        ax.bar_label(bars, labels=[f"{v:,.2f}" if name[:2] != "04" else f"{v:,}" for v in values], padding=4)
        ax.set(title=title, xlabel="Single-courier block (Solomon time units)", ylabel=y_label,
               ylim=(0, max(values)*1.16 or 1))
        ax.spines[["top", "right"]].set_visible(False)
        fig.savefig(out / name, dpi=160)
        plt.close(fig)

    families = ("C1", "C2", "R1", "R2", "RC1", "RC2")
    levels = (30, 60, 120)
    table = {(r["instance_family"], r["duration"]): 100*r["late_orders"]/r["orders"] for r in summary
             if r["split"] == r["population"] == "all"}
    grid = [[table[group, level] for level in levels] for group in families]
    fig, ax = plt.subplots(figsize=(7.5, 4.8), layout="constrained")
    image = ax.imshow(grid, cmap="Blues", vmin=0, aspect="auto")
    for i, values in enumerate(grid):
        for j, value in enumerate(values):
            ax.text(j, i, f"{value:.1f}%", ha="center", va="center",
                    color="white" if value > image.norm.vmax * .65 else "#1c2931")
    ax.set(xticks=range(len(levels)), xticklabels=levels, yticks=range(len(families)), yticklabels=families,
           title="Share of orders missing the service-start deadline", xlabel="Single-courier block (Solomon time units)")
    fig.colorbar(image, ax=ax, label="% of all orders")
    fig.savefig(out / "03_family_heatmap.png", dpi=160)
    plt.close(fig)

    normal, delayed, depot_due = representative
    labels = [str(stop.order_id) for stop in normal.stops] + ["Depot"]
    indices = list(range(len(labels)))
    fig, ax = plt.subplots(figsize=(8.6, 4.8), layout="constrained")
    ax.plot(indices, [s.service_started_at for s in normal.stops] + [normal.depot_return_at],
            "o-", label="Normal Reference", color="#337b9d")
    ax.plot(indices, [s.service_started_at for s in delayed.stops] + [delayed.depot_return_at],
            "o-", label="60-unit block", color="#b25436")
    ax.scatter(indices, [s.deadline for s in delayed.stops] + [depot_due],
               marker="x", color="#3b3b3b", label="Deadline")
    ax.axvspan(delayed.blocks[0].after_stops-.17, delayed.blocks[0].after_stops+.17,
               alpha=.16, color="#b25436", label="Stop preceding block")
    ax.set(xticks=indices, xticklabels=labels, title=f"RC101 · {delayed.vehicle_id} · seed 1",
           xlabel="Order ID in the original B route", ylabel="Service start or depot return (time units)")
    ax.legend(frameon=False, loc="upper left")
    ax.spines[["top", "right"]].set_visible(False)
    fig.savefig(out / "05_rc101_timeline.png", dpi=160)
    plt.close(fig)
