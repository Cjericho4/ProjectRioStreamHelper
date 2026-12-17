import { useRef, useState } from 'react';
import { toast } from 'sonner';
import { useStateStore } from '../../../context/store';
import { Button } from '../../../components/ui/button';

export function LeagueImport() {
    const picker = useRef(null);
    const prepare = useRef(false);
    const [busy, setBusy] = useState(false);
    const gameId = useStateStore(s => s.score?.[1]?.game_id);
    const active = useStateStore(s => s.score?.[1]?.clone_matchup);
    const session = useStateStore(s => s.score?.[1]?.clone_session);
    const phase = { waiting: 'Waiting for Rio', mismatch: 'Matchup mismatch', live: 'Live',
        final: 'Final', disconnected: 'Feed disconnected' }[session?.phase];

    function select(auto) {
        prepare.current = auto;
        picker.current.click();
    }

    async function update(files) {
        setBusy(true);
        try {
            let body;
            if (files) {
                const manifests = files.filter(f => f.name.endsWith('.mssb.json'));
                if (manifests.length !== 1) throw Error('Select one matchup.mssb.json and optional PNGs.');
                const file = manifests[0];
                if (file.size > 65536) throw Error('Manifest exceeds 64 KiB.');
                const doc = JSON.parse(await file.text());
                const clubs = `${doc.away.displayName} vs ${doc.home.displayName}`;
                const prompt = prepare.current
                    ? `Prepare ${clubs} for matching Fast Reset games until cleared?\nThe Rio fork checks the starting HUD and all 18 slots. The game image is unverified.`
                    : `Use ${clubs} for game ${gameId}?\nOnly the roster is checked. The game image and starting HUD are unverified.`;
                if (!window.confirm(prompt)) return;
                body = new FormData();
                body.append('manifest', file);
                for (const art of files.filter(f => /\.png$/i.test(f.name)).slice(0, 20)) {
                    if (art.size <= 2097152) body.append('artwork', art);
                }
            }
            const query = prepare.current ? '?prepare=true' : '?game_id=' + encodeURIComponent(gameId);
            const result = await fetch('/api/v1/rio/league' + (files ? query : ''), {
                method: files ? 'POST' : 'DELETE', body,
            });
            const data = await result.json();
            if (!result.ok) throw Error(typeof data.detail === 'string' ? data.detail : 'Check the matchup file.');
            if (data.missing) toast.warning('Missing or invalid artwork. Using default icons.');
        } catch (err) {
            toast.error(err.message);
        } finally {
            setBusy(false);
        }
    }
    return <>
        <input hidden type="file" multiple ref={picker} accept=".json,.png" onChange={event => {
            const files = Array.from(event.target.files);
            event.target.value = '';
            if (files.length) update(files);
        }} />
        {session && <span role="status" className="text-xs" title={`${session.away} vs ${session.home}`}>{phase}</span>}
        {active || session
            ? <Button variant="ghost" size="xs" disabled={busy} onClick={() => update(null)}>Clear league</Button>
            : <>
                <Button variant="ghost" size="xs" disabled={busy}
                    title="Select the Broadcast files before play. Requires broadcast.hud.json from the Rio fork."
                    onClick={() => select(true)}>Prepare league</Button>
                <Button variant="ghost" size="xs" disabled={busy || !gameId}
                    title="Confirm one live game using the decoded HUD"
                    onClick={() => select(false)}>Import league</Button>
            </>}
    </>;
}
