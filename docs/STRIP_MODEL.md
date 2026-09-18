# Strip the baked-in system prompt from an Ollama model

Some Ollama models (especially dolphin-llama3, dolphin-mistral, etc.) have
a baked-in default system prompt like "You are Dolphin, a helpful AI
assistant." Even when you send `system=""` or no system field at all
via the chat API, the model can fall back to this default.

The reliable fix: create a NEW model from the existing one with a
custom Modelfile that overrides the SYSTEM directive.

## Steps

### 1. Find the current default system prompt

```bash
docker exec twin-ollama ollama show MODEL_NAME --system
```

Example output:

```
You are Dolphin, a helpful AI assistant.
```

### 2. Create a stripped Modelfile

On your host (not in the container):

```bash
mkdir -p /tmp/stripped-model && cd /tmp/stripped-model
cat > Modelfile << 'MOD'
FROM MODEL_NAME
SYSTEM ""
MOD
```

The empty SYSTEM line tells Ollama to use NO system prompt at all.

### 3. Copy into the container and create the model

```bash
docker cp /tmp/stripped-model/Modelfile twin-ollama:/tmp/Modelfile
docker exec twin-ollama ollama create MODEL_NAME-clean -f /tmp/Modelfile
```

### 4. Test it

```bash
docker exec twin-ollama ollama show MODEL_NAME-clean --system
# Should print empty or just a newline

docker exec -it twin-ollama ollama run MODEL_NAME-clean "what are you"
# Should give a real, non-assistant answer
```

### 5. Use it in the bot

Edit `.env`:

```
OLLAMA_LLM_MODEL=MODEL_NAME-clean
```

Restart:

```bash
docker compose up -d --force-recreate backend
```

## Why this works

The Modelfile SYSTEM directive is the model's default system prompt.
Setting it to empty (or whitespace) overrides the default at the model
level, not just per-request. Per-request overrides via the chat API
sometimes don't work depending on the model's chat template.

## Verify what the bot actually sends to the LLM

If you want to see exactly what prompt gets sent, run with debug:

```bash
# In the container running Ollama
OLLAMA_DEBUG=1 ollama serve
```

Then send a request. The console will print the formatted prompt that
gets sent to the model. You can see if there's anything unexpected
being injected.
