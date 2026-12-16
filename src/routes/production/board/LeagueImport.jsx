import { useRef, useState } from 'react';
import { toast } from 'sonner';
import { useStateStore } from '../../../context/store';
import { Button } from '../../../components/ui/button';

export function LeagueImport() {
    const picker = useRef(null);
    const [busy, setBusy] = useState(false);
    const gameId = useStateStore(s => s.score?.[1]?.game_id);
    const active = useStateStore(s => s.score?.[1]?.clone_matchup);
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
                if (!window.confirm(`Use ${doc.away.displayName} vs ${doc.home.displayName} for game ${gameId}?\nOnly the roster is checked. The game image and starting HUD are unverified.`)) return;
                body = new FormData();
                body.append('manifest', file);
                for (const art of files.filter(f => /\.png$/i.test(f.name)).slice(0, 20)) {
                    if (art.size <= 2097152) body.append('artwork', art);
                }
            }
            const result = await fetch('/api/v1/rio/league?game_id=' + encodeURIComponent(gameId), {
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
        <Button variant="ghost" size="xs" disabled={busy || (!gameId && !active)}
            title="Select the matchup file and optional portrait and logo PNGs after a pitch"
            onClick={() => active ? update(null) : picker.current.click()}>
            {active ? 'Clear league' : 'Import league'}
        </Button>
    </>;
}
