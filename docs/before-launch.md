# Before launch

Things to do before vinylrip is published for other people to use.

- [ ] **Clean out `experiments/`.** It holds the scripts that compared vinylrip's own cleanup with
  the plugins (`experiments/plugins/`), about 1,000 lines that a user of the app doesn't need. Their
  results are kept in `docs/replacing-plugins.md`, and the scripts stay in the git history. Remove the
  "Reproducing" commands from that doc at the same time, or point them at an older commit.
- [ ] **Add a LICENSE.** Without one, nobody else may use the code. mutagen, which writes the tags, is
  GPL-2.0-or-later: the GPL is the simple choice, and a permissive license such as MIT is worth checking
  with a lawyer first.
