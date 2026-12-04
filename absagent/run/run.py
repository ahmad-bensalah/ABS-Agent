"""[cyan][bold]ABS-agent: an LLM agent for SRE incident response.[/bold][/cyan]

[cyan][bold]=== USAGE ===[/bold][/cyan]

[green]abs-agent <command> [options][/green]

Display usage instructions for a specific command:

[green]abs-agent <command> [bold]--help[/bold][/green]

[cyan][bold]=== INCIDENT RESPONSE ===[/bold][/cyan]

[bold][green]incident[/green][/bold]: Investigate one Prometheus alert (Alertmanager JSON): gather context, find the
    root cause, suggest remediation and optionally open a GitOps draft PR after your approval.
[bold][green]serve-alerts[/green][/bold]: Run a webhook receiver for Alertmanager and investigate each firing alert group.

[cyan][bold]=== CODE TASKS ===[/bold][/cyan]

[bold][green]run[/green][/bold] or [bold][green]r[/green][/bold]: Work on a single problem statement in a repository, e.g. a GitHub issue.
[bold][green]shell[/green][/bold] or [bold][green]sh[/green][/bold]: Interactive shell in the sandbox (experimental).

[cyan][bold]=== TRAJECTORIES ===[/bold][/cyan]

[bold][green]inspect[/green][/bold] or [bold][green]i[/green][/bold]: Open a trajectory file in a terminal viewer.
[bold][green]inspector[/green][/bold] or [bold][green]I[/green][/bold]: Open trajectories in a web viewer.
[bold][green]run-replay[/green][/bold]: Replay a trajectory or demo file.
"""

import argparse
import sys

import rich

COMMANDS = ["incident", "serve-alerts", "run", "r", "shell", "sh", "inspect", "i", "inspector", "I", "run-replay"]


def get_cli():
    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument("command", choices=COMMANDS, nargs="?")
    parser.add_argument("-h", "--help", action="store_true", help="Show this help message and exit")
    return parser


def main(args: list[str] | None = None):
    if args is None:
        args = sys.argv[1:]
    cli = get_cli()
    parsed_args, remaining_args = cli.parse_known_args(args)  # type: ignore
    command = parsed_args.command
    if parsed_args.help:
        if not command:
            rich.print(__doc__)
            sys.exit(0)
        remaining_args.append("--help")
    elif not command:
        cli.print_help()
        sys.exit(2)
    # Defer imports to avoid long loading times
    if command == "incident":
        from absagent.run.run_incident import run_from_cli as entry
    elif command == "serve-alerts":
        from absagent.run.serve_alerts import run_from_cli as entry
    elif command in ["run", "r"]:
        from absagent.run.run_single import run_from_cli as entry
    elif command in ["shell", "sh"]:
        from absagent.run.run_shell import run_from_cli as entry
    elif command in ["inspect", "i"]:
        from absagent.run.inspector_cli import main as entry
    elif command in ["inspector", "I"]:
        from absagent.inspector.server import run_from_cli as entry
    elif command == "run-replay":
        from absagent.run.run_replay import run_from_cli as entry
    else:  # pragma: no cover - argparse restricts choices
        msg = f"Unknown command: {command}"
        raise ValueError(msg)
    entry(remaining_args)


if __name__ == "__main__":
    sys.exit(main())
