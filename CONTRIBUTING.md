# Contributing to UAV SILM

Thank you for helping. Nobody pushes to `main` directly: every change arrives
as a **pull request**, the automatic tests run on it, and the project owner
reviews and merges it. That matters here: this software flies an aircraft
with no pilot and no radio link.

## Sending your files (no special access needed)

1. Sign in to GitHub and open <https://github.com/rometlehari-maker/uav-silm>.
   Press **Fork** (top right), then **Create fork**. You now have your own
   copy, `your-name/uav-silm`, where you can change anything.
2. In **your** copy, make a branch for the work: the branch menu (it says
   `main`) → type a name such as `visual-navigation` → **Create branch**.
3. Add your files on that branch:
   - in the browser: **Add file → Upload files**, drag them in, write a
     short description, **Commit changes**; or
   - with git on your computer:

     ```bash
     git clone https://github.com/YOUR-NAME/uav-silm
     cd uav-silm
     git switch -c visual-navigation
     # copy your files in, then:
     git add -A
     git commit -m "Picture-based navigation: first version"
     git push -u origin visual-navigation
     ```

4. GitHub then shows **Compare & pull request**. Press it. The pull request
   goes into `rometlehari-maker/uav-silm`, branch `main`. Describe what the
   files do and how you tested them, then **Create pull request**.
5. The tests start by themselves (the owner may have to press **Approve and
   run** the first time). Fix anything they report by pushing to the same
   branch; the pull request updates itself.

## Where things go

| What | Where |
|---|---|
| Picture-based (visual) navigation that runs on the Raspberry Pi | a new folder `onboard/visual_nav/`, with a `README.md` saying what it does, what it needs and how it was tested |
| Lua scripts for the flight controller (ArduPilot) | `onboard/ardupilot/scripts/` |
| ArduPilot parameter changes | describe them in the pull request; `onboard/ardupilot/gps_denied_failsafe.param` is changed only by the owner |
| Tests | `onboard/tests/test_<name>.py` (pytest) |
| Large files (videos, datasets, models over a few MB) | not in the repository: put a download link and its licence in your README |

## Before you open the pull request

- Run the tests from the `onboard` folder: `python3 -m pytest -q`
  (they need the packages in `onboard/requirements.txt`).
- Anything that can steer the aircraft must say how it fails safe: what
  happens when the picture is dark, blurred, or shows the wrong place.
- Only code and pictures you may share: say where each came from and under
  which licence (see `onboard/THIRD_PARTY_NOTICES.md`). The project's own
  code is MIT.
