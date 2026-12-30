import {onBeforeUnmount, onMounted} from 'vue';

// The server writes the heartbeat. Browser timer throttling, minimizing and
// hidden tabs cannot expire a window; closing it disconnects the stream.
export function useWorkshopWindow() {
    let windowConnection: EventSource | undefined;
    onMounted(() => {
        if (typeof EventSource !== 'undefined') {
            windowConnection = new EventSource('/api/booth/window');
        }
    });
    onBeforeUnmount(() => windowConnection?.close());
}
