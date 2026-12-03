import type { JSX } from 'preact';
import { getRooms } from '../../editor/api';
import { compassText } from '../../geometry/frame';
import { plural } from '../../shell/format';
import { Link } from '../../shell/router';
import { useResource } from '../../api';
import { ListRow } from '../../ui/ListRow';
import { EmptyState, ErrorState, Loading } from '../../ui/States';
import '../../editor/editor.css';

export function Rooms(): JSX.Element {
  const rooms = useResource(getRooms);
  const list = rooms.data?.rooms ?? [];
  const indoor = list.filter((r) => r.kind !== 'outdoor');
  const outdoor = list.filter((r) => r.kind === 'outdoor' && r.plants.length > 0);
  return (
    <main>
      <h1>Rooms</h1>
      {rooms.status === 'loading' && !rooms.data && <Loading />}
      {rooms.status === 'error' && <ErrorState error={rooms.error} onRetry={rooms.reload} />}
      {rooms.data && list.length === 0 && (
        <EmptyState title="No rooms yet" hint="Add a room from the chat; then set its size and windows here." />
      )}
      {indoor.length > 0 && (
        <div class="list">
          {indoor.map((room) => (
            <ListRow
              key={room.room_id}
              title={room.name}
              subtitle={`${plural(room.plant_count, 'plant')} · wall A faces ${compassText(room.rotation_deg)}`}
              href={`/rooms/${room.room_id}`}
              trailing="›"
            />
          ))}
        </div>
      )}
      {outdoor.length > 0 && (
        <>
          <h2 class="section">Outdoor plants</h2>
          <div class="list">
            {outdoor.flatMap((room) =>
              room.plants.map((plant) => (
                <ListRow
                  key={plant.plant_id}
                  title={plant.nickname}
                  subtitle={`${room.name} · faces ${compassText(room.rotation_deg)}`}
                  href={`/plants/${plant.plant_id}/outdoor`}
                  trailing="›"
                />
              )),
            )}
          </div>
        </>
      )}
      <p>
        <Link href="/" class="back-link">Home</Link>
      </p>
    </main>
  );
}
