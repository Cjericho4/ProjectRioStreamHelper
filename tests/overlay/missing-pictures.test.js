// @vitest-environment jsdom
import { describe, it, expect, beforeEach, vi } from 'vitest';
import { createThemeEngine } from '../../public/layout/lib/svg-theme-engine.js';

/*
 * PRSH ships no MSB pictures, so a side's logo is a 404 until the producer
 * imports the pack. The place stays empty then: no broken-image icon, on any
 * element the theme engine draws, and nothing around it moves.
 */

const THEME = `<svg xmlns="http://www.w3.org/2000/svg">
  <image data-slot="s1-logo" x="42" width="46" opacity="0"/>
  <text data-slot="s1-name" x="100">Player One</text>
</svg>`;

describe('a picture that is not there', () => {
    let engine;
    let logo;

    beforeEach(async () => {
        globalThis.OverlayBase = { BASE_URL: '' };
        globalThis.fetch = vi.fn(async () => ({ ok: true, text: async () => THEME }));
        const host = document.createElement('div');
        document.body.replaceChildren(host);
        engine = createThemeEngine({ host, element: 'scoreboard-l', fallbackSvg: THEME });
        await engine.ensureTheme('default');
        logo = engine.slots['s1-logo'];
    });

    const visible = () => logo.style.visibility !== 'hidden' && logo.getAttribute('opacity') === '1';

    it('is hidden, and stays hidden through the next updates', () => {
        engine.setImage('s1-logo', '/game_assets/msb/teamLogos/1.png');
        logo.dispatchEvent(new Event('error'));
        expect(visible()).toBe(false);
        // Every state update binds the same picture again
        engine.setImage('s1-logo', '/game_assets/msb/teamLogos/1.png');
        expect(visible()).toBe(false);
        expect(logo.getAttribute('x')).toBe('42');
        expect(engine.slots['s1-name'].getAttribute('x')).toBe('100');
    });

    it('comes back with a picture that loads', () => {
        engine.setImage('s1-logo', '/game_assets/msb/teamLogos/1.png');
        logo.dispatchEvent(new Event('error'));
        engine.setImage('s1-logo', '/user_logos/league.png');
        logo.dispatchEvent(new Event('load'));
        expect(visible()).toBe(true);
    });

    it('is still hidden by an empty url', () => {
        engine.setImage('s1-logo', '/game_assets/msb/teamLogos/1.png');
        logo.dispatchEvent(new Event('load'));
        expect(visible()).toBe(true);
        engine.setImage('s1-logo', '');
        expect(visible()).toBe(false);
    });
});
