import React from 'react';
import { motion, AnimatePresence } from 'framer-motion';

/**
 * WindowNode renders a single "window" on the game board and animates a
 * monster sprite sliding up from the bottom of the bounding box.
 *
 * The sprite is clipped to the bounding box so it appears to emerge from the
 * window opening rather than floating on top of it.
 *
 * Props:
 *   window    {{ id, x, y, width, height }} – Window position/size.
 *   spriteUrl {string}  – Image URL for the monster sprite.
 *   isWhacked {boolean} – Whether this window has been scored already.
 *   onWhack   {()=>void} – Callback invoked when the player taps or clicks the monster (on pointer down).
 *   showHitMarker {boolean} – Show the score pop (hitText) rising out of the window.
 *   hitText   {string}  – The score pop's text.
 *   wasHit    {boolean} – The sprite leaves because it was hit: squash instead of sliding down.
 *   debugBounds {boolean} – Whether to show calibration outlines.
 *   renderSprite {boolean} – Whether to animate and render a sprite in the window.
 */
const SPRITE_VARIANTS = {
  hidden: { y: '100%', scaleY: 1, opacity: 1 },
  shown: { y: '0%', scaleY: 1, opacity: 1 },
  gone: (wasHit) =>
    wasHit
      ? { scaleY: 0.2, opacity: 0, transition: { duration: 0.15 } }
      : { y: '100%', transition: { type: 'spring', stiffness: 260, damping: 20 } },
};

export default function WindowNode({
  window: win,
  windowId,
  activeSpriteUrl = '',
  showMissMarker = false,
  showHitMarker = false,
  hitText = '+1',
  wasHit = false,
  onWhack,
  debugBounds = false,
  renderSprite = true,
}) {
  const visible = renderSprite && Boolean(activeSpriteUrl);

  // Pointer down, not click: a click fires only after the finger lifts, and two fingers at once do not both click.
  function handlePointerDown(event) {
    event.preventDefault();
    if (!visible) return;
    if (visible && activeSpriteUrl) {
      onWhack(windowId, activeSpriteUrl);
    }
  }

  return (
    <div
      className={`window-node${debugBounds ? ' debug' : ''}`}
      style={{
        position: 'absolute',
        left: win.x,
        top: win.y,
        width: win.width,
        height: win.height,
        overflow: 'hidden', // Clip sprite to bounding box (mask effect)
        cursor: renderSprite && visible ? 'pointer' : 'default',
      }}
      onPointerDown={handlePointerDown}
    >
      {/* `custom` hands the exit its reason at the moment the sprite leaves: a removed child keeps its old props. */}
      <AnimatePresence custom={wasHit}>
        {visible && (
          <motion.img
            key={activeSpriteUrl}
            src={activeSpriteUrl}
            alt="Monster"
            draggable={false}
            className="monster-sprite"
            style={{
              position: 'absolute',
              bottom: 0,
              left: 0,
              width: '100%',
              height: '100%',
              objectFit: 'contain',
              objectPosition: 'bottom',
              transformOrigin: 'bottom',
            }}
            // Slide up from below the bounding box. On exit, a hit squashes the sprite; a timeout slides it down.
            custom={wasHit}
            variants={SPRITE_VARIANTS}
            initial="hidden"
            animate="shown"
            exit="gone"
            transition={{ type: 'spring', stiffness: 260, damping: 20 }}
          />
        )}
      </AnimatePresence>

      <AnimatePresence>
        {showHitMarker && (
          <motion.div
            key="hit-pop"
            className="hit-pop"
            initial={{ opacity: 1, y: 0 }}
            animate={{ opacity: 0, y: -30 }}
            exit={{ opacity: 0 }}
            transition={{ duration: 0.4, ease: 'easeOut' }}
          >
            {hitText}
          </motion.div>
        )}
      </AnimatePresence>

      <AnimatePresence>
        {showMissMarker && !visible && (
          <motion.div
            key="miss-marker"
            className="miss-marker"
            initial={{ opacity: 0, scale: 0.6 }}
            animate={{ opacity: 1, scale: 1 }}
            exit={{ opacity: 0, scale: 1.15 }}
            transition={{ duration: 0.2 }}
          >
            X
          </motion.div>
        )}
      </AnimatePresence>

      {/* Subtle window frame overlay */}
      <div
        className="window-frame"
        style={{
          position: 'absolute',
          inset: 0,
          borderRadius: 4,
          pointerEvents: 'none',
        }}
      />
    </div>
  );
}
