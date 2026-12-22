# Level Generation State Diagram

This document describes the high-level flow that starts after clicking **Generate Level**.

## State Diagram

```mermaid
stateDiagram-v2
    [*] --> GenerateClicked

    GenerateClicked --> InitClientState : reset UI/loading state
    InitClientState --> OpenSSERequest : POST /generate-level

    OpenSSERequest --> GenerateConfig : AI text config
    GenerateConfig --> EmitSpriteCount : event: sprite_count

    state ParallelWork {
        [*] --> SpriteGeneration
        [*] --> BackgroundGeneration

        state SpriteGeneration {
            [*] --> StartSprites
            StartSprites --> EmitSprite : event: sprite (per sprite)
            EmitSprite --> EmitSprite : until all sprites complete
            EmitSprite --> SpritesDone
        }

        state BackgroundGeneration {
            [*] --> AttemptLoop
            AttemptLoop --> EmitBackgroundImage : event: background_image (Making Sausage)
            EmitBackgroundImage --> EmitBackgroundAttempt : event: background_attempt
            EmitBackgroundAttempt --> AttemptLoop : retrying
            EmitBackgroundAttempt --> BackgroundAccepted : success
            EmitBackgroundAttempt --> BackgroundRejected : last attempt failed
        }
    }

    EmitSpriteCount --> ParallelWork
    ParallelWork --> OutlineWindows : boundary crop + mask removal + window outlining

    OutlineWindows --> PlayableWindows : playable_windows + level_problems

    PlayableWindows --> BuildLayout : valid level (6 to 9 playable windows)
    PlayableWindows --> EmitGenerationFailed : not valid, or background rejected or empty

    BuildLayout --> EmitLayout : event: layout
    EmitLayout --> SaveLevel : persist level JSON (not in Making Sausage)
    SaveLevel --> EmitDone : event: done
    EmitGenerationFailed --> EmitDone : event: generation_failed, nothing saved
    EmitDone --> [*]

    OpenSSERequest --> ErrorState : request/stream error
    GenerateConfig --> ErrorState : config failure (fallback config)
    ParallelWork --> ErrorState : unrecoverable failure
    ErrorState --> [*]
```

## What You See In The UI

1. Client initialization
- Clears prior level state.
- Starts loading phase and timeout countdown.

2. Early stream events
- `sprite_count` arrives first so placeholders can render.
- `sprite` events arrive as each sprite completes.

3. Background retries (Making Sausage)
- Each attempt can emit:
  - `background_image`: preview image for that attempt.
  - `background_attempt`: attempt number and status (`retrying`/`success`).
- There are up to 3 attempts. Attempts 1 and 2 ask for fuchsia `#FF00FF`; attempt 3 asks for lime `#A7EF46`.
- An attempt is valid when both hold:
    - Gemini occupied-window check (`has_occupied_windows`) is false.
    - `level_problems` is empty: the level has 6 to 9 playable windows (`backend/ai/level_rules.py`).
- While a retry runs, the loading line reads "Attempt 2 of 3: the last picture didn't have enough windows."
- The server waits for the background task to finish. It never cancels a retry.

4. Windows
- The level's windows are `playable_windows` of the outlined windows: big enough, not overlapping, at most 9.
- Window positions from the text model are never used. There is no fallback.

5. Finalization
- Valid level: `layout` is emitted with background URLs, windows, and metadata. The level is saved, except in Making Sausage. `done` is emitted.
- Not valid: `generation_failed` is emitted with `{attempts, problems}`, then `done`. No `layout`, nothing saved. The player sees "Couldn't build a good level", with Try again and Saved levels.

## Notes

- In Making Sausage mode, background images are surfaced as soon as each attempt returns.
- The UI timeout is a countdown indicator, not a hard cancellation of the backend request.
- A level that fails the rule is never saved or shown as playable.

## Sequence Diagram

```mermaid
sequenceDiagram
    autonumber
    participant U as User
    participant C as Client (React)
    participant B as Backend (/generate-level SSE)
    participant G as Gemini APIs
    participant W as Window Outliner
    participant S as Storage (JSON)

    U->>C: Click Generate Level
    C->>B: POST /generate-level (SSE)

    B->>G: generate_level_config(theme)
    G-->>B: config (title, monster names and descriptions)
    B-->>C: event sprite_count

    par Sprite generation (concurrent)
        loop per sprite
            B->>G: generate_sprite(description)
            G-->>B: sprite image
            B-->>C: event sprite(index, url)
        end
    and Background generation (concurrent)
        loop attempt 1..3
            B->>G: generate background image
            G-->>B: attempt image
            opt Making Sausage mode
                B-->>C: event background_image (attempt preview)
            end
            B-->>C: event background_attempt(status)

            B->>G: occupied-window check on attempt image
            G-->>B: has_occupied_windows true/false
            B->>W: outline_windows_from_image(attempt image, requested key color)
            W-->>B: windows + key color
            note over B: playable_windows + level_problems
            alt valid
                break accept image
            else retry
                note over B: continue to next attempt
            end
        end

    end

    B->>W: outline_windows_from_image(background, selected key color)
    W-->>B: windows + cropped background + processed background + overlay + boundary metadata

    B->>B: playable_windows + level_problems

    alt valid level
        B-->>C: event layout (backgrounds, windows, metadata)
        opt not Making Sausage
            B->>S: save_level(level JSON)
            S-->>B: saved
        end
        B-->>C: event done
        C-->>U: Render playable level
    else not valid
        B-->>C: event generation_failed (attempts, problems)
        B-->>C: event done
        C-->>U: Couldn't build a good level: Try again or Saved levels
    end
```
