# orberad-homebox-pack: models

Two servers, set up separately, in `config.toml` only. One can be on this computer and the other
outside, and either can be left out. There is no default model: name one.

| provider | address | key |
|---|---|---|
| `openai`, `openrouter`, `mistral`, `gemini` | built in | needed |
| `ollama` | yours | optional |
| `custom` (an OpenAI-compatible server) | yours | optional |

Ollama on this computer:

```toml
[plugins.homebox-pack]
vision_provider = "ollama"
vision_url = "http://127.0.0.1:11434"
vision_model = "YOUR-PICTURE-MODEL"
text_provider = "ollama"
text_url = "http://127.0.0.1:11434"
text_model = "YOUR-TEXT-MODEL"
```

Your own OpenAI-compatible server:

```toml
[plugins.homebox-pack]
vision_provider = "custom"
vision_url = "https://models.example.com/v1"
vision_model = "YOUR-PICTURE-MODEL"
vision_key_file = "/home/alice/.config/orberad-homebox-pack/key"
```

A provider:

```toml
[plugins.homebox-pack]
text_provider = "openai"
text_model = "YOUR-TEXT-MODEL"
text_key_file = "/home/alice/.config/orberad-homebox-pack/key"
```

The key file holds the key on one line, is named with its full path (no `~`), and must be readable by
you only (`chmod 600`). Restart the web server after a change.

Plain `http` is used for this computer. For another machine it needs `vision_allow_http` or
`text_allow_http`, and a key is **never** sent over `http` to another machine. A model whose
name says `-cloud` or `:cloud` is refused for `ollama`, and for any server on this computer or your
network, because a local Ollama passes it on to the internet.

What is sent to a model, and when, is in the [README](../README.md#what-is-sent-where).
