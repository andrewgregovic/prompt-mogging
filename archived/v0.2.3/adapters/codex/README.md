# Install in local Codex

Enable this in a dedicated checkout of Prompt Mogging:

```sh
mkdir -p .codex
cp -n adapters/codex/hooks.example.json .codex/hooks.json
```

If the checkout already has a hooks file, merge its `UserPromptSubmit` entries instead. Start or restart a local Codex session there. Review and trust this hook in desktop hook settings or through `/hooks` in the CLI. This is a one-time step for the current hook definition. In a different project, set the command to the absolute path of the script in your Prompt Mogging checkout.

Send a normal message. Codex calls the hook and adds its policy before answering. Try a routine conversion first, followed by a consequential proposal with a known missing prerequisite. The first answer should stay quiet. The second should surface the missing prerequisite. You can type `mog status` to inspect the policy's reported mode.

This uses local Codex orchestration. See [Codex hook configuration](https://learn.chatgpt.com/docs/hooks#userpromptsubmit).
