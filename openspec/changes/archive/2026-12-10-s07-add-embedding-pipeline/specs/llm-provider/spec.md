## MODIFIED Requirements

### Requirement: Interfaz mínima de proveedor
El sistema SHALL exponer una interfaz común de proveedor LLM que reciba el system prompt y una lista ordenada de mensajes de conversación (cada uno con `role` `user` o `assistant` y `content`) y devuelva un resultado con: `text`, `model` y `provider` **efectivos** (el modelo configurado, sin prefijo, del despliegue que respondió, y su proveedor), `input_tokens`, `output_tokens`, `truncated` (`true` si la generación terminó por alcanzar el límite de tokens), `fallback_used` (`true` si respondió el modelo de respaldo), `cache_hit` (`true` si la respuesta vino de la caché) y `latency_ms`. La implementación MUST hacer las llamadas mediante LiteLLM, que traduce al formato de cada proveedor: en OpenAI el system prompt va como primer mensaje `system` seguido de la conversación; en Anthropic va en el parámetro `system` y la conversación en `messages`. Ningún módulo fuera de `app/services` MUST importar LiteLLM ni los SDK de los proveedores, con una única excepción: `app/embedding_pipeline/embedder.py` MUST usar el SDK de OpenAI (`openai`) para generar embeddings. Esos embeddings no pasan por LiteLLM ni tienen fallback, porque los vectores de modelos distintos no son comparables. Ningún otro módulo de `app/embedding_pipeline/` importa LiteLLM ni los SDK.

#### Scenario: Llamada con un modelo de OpenAI
- **GIVEN** `PRIMARY_MODEL=gpt-4o-mini`
- **WHEN** se solicita una generación
- **THEN** el despliegue primario usa el modelo `gpt-4o-mini` de OpenAI y recibe el mensaje `system` seguido de los mensajes de la conversación en el mismo orden, y el resultado incluye el texto y los tokens que informa la API

#### Scenario: Llamada con un modelo de Anthropic
- **GIVEN** `PRIMARY_MODEL=claude-haiku-4-5`
- **WHEN** se solicita una generación
- **THEN** la llamada se dirige a Anthropic con el system prompt y los mensajes de la conversación en el mismo orden, y el resultado tiene `provider = "anthropic"` y los tokens que informa la API

#### Scenario: Conversación de varios turnos
- **GIVEN** los mensajes `user`, `assistant`, `user`
- **WHEN** se solicita una generación
- **THEN** LiteLLM recibe los tres mensajes con sus roles y contenidos sin modificar, y ningún mensaje de la conversación aparece dentro del system prompt

#### Scenario: Mismos parámetros en ambos modos
- **WHEN** se solicita una generación normal y una en streaming con las mismas entradas
- **THEN** LiteLLM recibe en ambas llamadas el mismo modelo, los mismos mensajes y el mismo límite de tokens, y la de streaming añade solo los parámetros propios del streaming

#### Scenario: Excepción acotada de los embeddings
- **WHEN** se analizan los imports de `app/` y `streamlit_app.py`
- **THEN** los únicos módulos fuera de `app/services` que importan un SDK de proveedor son `app/embedding_pipeline/embedder.py` (solo `openai`), y ningún módulo de `app/embedding_pipeline/` importa `litellm`, `instructor` ni `anthropic`
