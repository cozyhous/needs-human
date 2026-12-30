"""The commands `nhctl setup ...`: they look at an installation, plan its steps and carry them out.

- run.py         the list of the steps, and the commands
- base.py        running other programs, steps, actions and the ID of a plan
- context.py     what every step needs: the instance folder, its settings as far as they are there, GitHub and the notes
- record.py      what setup remembers on this Mac: IDs, things that it is making, and what a person has confirmed
- making.py      making something that has no ID yet
- files.py       files of the instance: change, show, commit and push them
- yamltext.py    changing single values in a YAML file
- github.py      GitHub with the login of the owner (gh)
- local.py       the steps on this Mac: the settings, the projects and the issue forms
- repository.py  the issue repository
- labels.py      its labels
- board.py       the board with its fields, views and workflows
- app.py         the GitHub App and its installation, and the commands for its key
- manifest.py    the local page that the browser comes back to when GitHub has made the App
- keychain.py    the key in the Keychain
- watches.py     the baselines of the watches
- agents.py      the skills and the global instructions of the agents
- orca.py        the bot and its automations
- trial.py       the final check, from a decision of an agent back into its session
- health.py      whether the last scheduled check has read everything

`status` and `plan` change nothing. `apply` carries out a plan that somebody has seen: it computes the plan again and stops when
that is another one.
"""
