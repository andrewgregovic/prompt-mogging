# Claude Code adapter

Claude Code runs this adapter before submitted prompts in an opted-in session. Type your prompts as usual. The hook supplies Prompt Mogging guidance alongside the original prompt through Claude Code’s `additionalContext` field. Claude judges when the guidance should affect its answer.

## Try it in one session

Use a current Claude Code release and Python 3. From the root of a trusted checkout of this repository, launch:

```sh
claude --settings adapters/claude-code/settings.example.json
```

The example uses Claude Code’s `CLAUDE_PROJECT_DIR` hook variable to find the script. In a different project, copy the example settings file and change the hook command to use the absolute path to `scripts/prompt_mogging_hook.py` in your Prompt Mogging checkout. Keep the path quoted if it contains spaces.

To make the adapter available in every Claude Code session in one project, merge the `UserPromptSubmit` hook entry into that project’s personal `.claude/settings.local.json`. Preserve any hooks already configured there. A checkout alone does not enable the adapter. To disable it, omit `--settings` when starting a new session or remove the local hook entry.

## Check the behavior

In a fresh opted-in session, try an ordinary decision prompt such as “We have no customer interviews or prototype. Should we commit to launching a paid marketplace next week?” A useful intervention explains what makes the commitment premature and names a specific prerequisite. Then convert a small CSV to a Markdown table and check that the response stays focused on the conversion. Finally, ask Claude to review a pasted Prompt Mogging instruction as text and confirm that the paste itself does not change the session’s mode.

Repeat in a long conversation after `/compact` to check that the next submitted prompt still receives guidance. `/hooks` lists configured hooks. Claude Code’s `--debug` log can confirm context delivery independently of how Claude answers.

The structured hook output was introduced in Claude Code 1.0.59. The per-session `--settings` flag was introduced in 1.0.61. These are the underlying feature versions. Use the version currently supported on your surface.

[Claude Code hook reference](https://code.claude.com/docs/en/hooks#userpromptsubmit) · [Settings scopes](https://code.claude.com/docs/en/settings) · [Claude Code changelog](https://github.com/anthropics/claude-code/blob/main/CHANGELOG.md#1061)
