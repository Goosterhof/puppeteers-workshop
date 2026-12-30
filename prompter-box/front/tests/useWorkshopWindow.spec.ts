import {mount} from '@vue/test-utils';
import {afterEach, describe, expect, it, vi} from 'vitest';
import {defineComponent} from 'vue';
import {useWorkshopWindow} from '../src/composables/useWorkshopWindow';

describe('the Workshop window lifetime', () => {
    afterEach(() => vi.unstubAllGlobals());

    it('keeps its stream while hidden and closes it when the app unmounts', () => {
        const close = vi.fn<() => void>();
        const opened: string[] = [];
        vi.stubGlobal('EventSource', class {
            constructor(url: string) { opened.push(url); }
            close = close;
        });
        const app = mount(defineComponent({setup() { useWorkshopWindow(); return () => null; }}));
        expect(opened).toStrictEqual(['/api/booth/window']);
        document.dispatchEvent(new Event('visibilitychange'));
        expect(close).not.toHaveBeenCalled();
        app.unmount();
        expect(close).toHaveBeenCalledOnce();
    });
});
