# Model plugins

The plant-health model (the **Model** tab: what keeps the plant healthy, and what watering to try) is a plugin: one Python file. The app can update it, go back to the previous one, save it to share, install one someone sent, and propose it as a pull request, all from **Model → Model plugin**.

| File | What it is |
| --- | --- |
| `model/plant_health.py` | The model that comes with the app. Its version is in its `PLUGIN` description. |
| `model/contrib/` | Models people have proposed from their app, as pull requests. |

## How the app uses a plugin

1. **Reads it without running it.** It needs a `PLUGIN` description (`api`, `id`, `name`, `version`, `author`, `summary`), `PREDICTORS`, `MIN_RESPONSES`, `fit()` and `recommend()`. It may only import `math`, `time`, `statistics`, `random`, `collections`, `itertools`, `functools`, `bisect` and `numpy`, and can't use `open`, `eval`, `exec`, `__import__` or double-underscore names.
2. **Tests it on made-up data** in a separate Python process, with a time limit. `fit()` and `recommend()` must return what the Model tab needs.
3. **Uses it.** Installed models are kept in `~/.giga-waterer/plugins/model/`, so they survive app updates. If the app later brings a newer version of the same plugin, that one is used.

These checks catch mistakes, but they are not a sandbox: a plugin is code that runs on your computer. Only install model files from people you trust.

The full contract (what `fit()` gets and must return, and the features available) is at the top of `model/plant_health.py`.

## Updates from GitHub

**Check for a newer model** reads `app/plugins/model/plant_health.py` on the **main** branch. With **Update automatically** on (**1 Setup → This app**, on by default), the app checks every 6 hours. It updates the model by itself only if the new one is the same plugin (same `id`) with a higher version, and you didn't install a different model from a file.

## Making a new version

1. Change `model/plant_health.py` and raise `version` in its `PLUGIN` description.
2. Check it: `cd app && .venv/bin/python -c "from waterer import plugins as P; s = open(P.BUNDLED).read(); print(P.inspect(s)); print(P.self_test(s))"`
3. Commit to main. Apps with automatic updates pick it up within 6 hours.

## Reviewing a proposed model

A pull request from the app adds `model/contrib/<id>-<version>.py`. Read the code: it will run on the computers of everyone who installs it. To make it the default, copy it over `model/plant_health.py`, keeping a higher `version`.
