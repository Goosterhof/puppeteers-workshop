import {flushPromises, mount} from '@vue/test-utils';
import {afterEach, beforeEach, describe, expect, it, vi} from 'vitest';
import MachineRoom from '../src/components/MachineRoom.vue';

const {apiMock} = vi.hoisted(() => ({apiMock: vi.fn<(path: string, body?: unknown) => Promise<unknown>>()}));
vi.mock('../src/composables/useBoothApi', () => ({api: apiMock}));

function names(faceState = 'ready', updateState = 'unchecked') {
    const engine = {installed: true, version: '12.3', commit: 'a'.repeat(40), modified: false,
        upstream_url: 'https://github.com/deepbeepmeep/Wan2GP', state: 'on-demand',
        message: 'Starts for each take.', update: {state: updateState}};
    return {checking: false, face_log: '/invented/face-shop.log', machines: {
        face: {...engine, name: 'ComfyUI', version: '0.27.0', state: faceState},
        stage: {...engine, name: 'Wan2GP'},
    }};
}

beforeEach(() => {
    vi.useFakeTimers();
    apiMock.mockReset();
    apiMock.mockImplementation(path => Promise.resolve(path === '/api/machines' ? names() : {}));
});
afterEach(() => vi.useRealTimers());

describe('Machine nameplates', () => {
    it('starts Face on entry and shows installed code without checking upstream automatically', async () => {
        const w = mount(MachineRoom);
        await flushPromises();
        expect(apiMock).toHaveBeenCalledWith('/api/machines/start-face', {});
        expect(w.get('[data-machine="face"]').text()).toContain('Installed: 0.27.0');
        expect(w.get('[data-machine="stage"]').text()).toContain('12.3');
        expect(w.get('summary').text()).toContain('Stage on-demand');
        expect(apiMock).not.toHaveBeenCalledWith('/api/machines/check-updates', expect.anything());
        expect(w.text()).toContain('Updates not checked');
        w.unmount();
    });

    it('checks only on request and tells modified checkouts to obtain review', async () => {
        const payload = names('ready', 'available');
        payload.machines.stage.modified = true;
        apiMock.mockImplementation(path => Promise.resolve(path === '/api/machines' ? payload : {}));
        const w = mount(MachineRoom);
        await flushPromises();
        await w.findAll('button').find(b => b.text() === 'Check for updates')!.trigger('click');
        await flushPromises();
        expect(apiMock).toHaveBeenCalledWith('/api/machines/check-updates', {});
        expect(w.text()).toContain('Update available');
        expect(w.text()).toContain('locally modified — review before updating');
        w.unmount();
    });

    it('shows failed startup with recovery and notices later service loss', async () => {
        apiMock.mockImplementation(path => Promise.resolve(path === '/api/machines' ? names('failed') : {}));
        const w = mount(MachineRoom);
        await flushPromises();
        expect(w.text()).toContain('/invented/face-shop.log');
        expect(w.findAll('button').some(b => b.text() === 'Start Face Shop')).toBe(true);
        apiMock.mockImplementation(path => Promise.resolve(path === '/api/machines' ? names('stopped') : {}));
        await vi.advanceTimersByTimeAsync(5000);
        expect(w.get('summary').text()).toContain('Face stopped');
        w.unmount();
        const calls = apiMock.mock.calls.length;
        await vi.advanceTimersByTimeAsync(10000);
        expect(apiMock.mock.calls).toHaveLength(calls);
    });

    it('keeps errors visible when the booth cannot be reached', async () => {
        apiMock.mockRejectedValue(new Error('The booth lost the line'));
        const w = mount(MachineRoom);
        await flushPromises();
        expect(w.get('[role="alert"]').text()).toContain('lost the line');
        expect(w.text()).toContain('Retry connection');
        w.unmount();
    });
});
