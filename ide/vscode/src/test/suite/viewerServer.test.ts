//
// PartCAD, 2026
//
// Licensed under Apache License, Version 2.0.
//
// How the viewer's port is bound, and how what the window starts is told it (#1150).
//

import * as assert from 'assert';
import * as net from 'net';
import * as vscode from 'vscode';

import { listenOptions, PartcadViewerServer } from '../../viewer/PartcadViewerServer';
import { PARTCAD_IDE_HOST, PARTCAD_IDE_PORT } from '../../viewer/protocol';
import {
    advertiseViewerPort,
    tellViewerPort,
    VIEWER_PORT_ENV,
    VIEWER_PORT_METHOD,
    withViewerPort,
} from '../../viewer/windowPort';

type MaybeReusePort = net.ListenOptions & { reusePort?: boolean };

suite('Binding the viewer port', () => {
    test('the port and the loopback host are always asked for', () => {
        const options = listenOptions(PARTCAD_IDE_PORT, PARTCAD_IDE_HOST);
        assert.strictEqual(options.port, PARTCAD_IDE_PORT);
        assert.strictEqual(options.host, PARTCAD_IDE_HOST);
    });

    test('SO_REUSEPORT is never asked for', () => {
        // Where libuv lacks it -- Windows, macOS -- `listen` fails with ENOTSUP
        // rather than ignoring it; where it has it -- Linux -- two windows share
        // the port and the kernel hands each show to one of them at random. A
        // window that finds the port taken listens on one of its own (#1150).
        const options = listenOptions(PARTCAD_IDE_PORT, PARTCAD_IDE_HOST) as MaybeReusePort;
        assert.strictEqual(options.reusePort, undefined);
    });

    test('the options really bind', async () => {
        // The assertion the two above cannot make: whatever this platform is,
        // a server started with these options listens.
        const server = net.createServer();
        try {
            await new Promise<void>((resolve, reject) => {
                server.once('error', reject);
                // Port 0: the constant one may be held by a viewer this very
                // window is running.
                server.listen({ ...listenOptions(0, PARTCAD_IDE_HOST) }, resolve);
            });
            assert.ok(server.listening);
        } finally {
            server.close();
        }
    });
});

/** A loopback port free a moment ago. */
async function freePort(): Promise<number> {
    const probe = net.createServer();
    await new Promise<void>((resolve) => probe.listen(0, PARTCAD_IDE_HOST, resolve));
    const port = (probe.address() as net.AddressInfo).port;
    await new Promise<void>((resolve) => probe.close(() => resolve()));
    return port;
}

/** Whether something listens at 'port' on loopback. */
function listensAt(port: number): Promise<boolean> {
    return new Promise((resolve) => {
        const socket = net.connect(port, PARTCAD_IDE_HOST);
        socket.once('connect', () => {
            socket.destroy();
            resolve(true);
        });
        socket.once('error', () => resolve(false));
    });
}

suite('A window whose port another window holds (#1150)', () => {
    test('the first window keeps the port, and the second listens on one of its own', async () => {
        const port = await freePort();
        const first = new PartcadViewerServer(port);
        const second = new PartcadViewerServer(port);
        try {
            await first.start();
            await second.start();
            assert.strictEqual(first.boundPort, port);
            assert.ok(second.boundPort !== undefined, 'the second window has a viewer');
            assert.notStrictEqual(second.boundPort, port);
            assert.ok(await listensAt(second.boundPort!));
        } finally {
            second.dispose();
            first.dispose();
        }
    });

    test('a window whose port was taken keeps its own once the port is free again', async () => {
        // Its terminals and its daemon connection were told its own port; a
        // move would strand them.
        const port = await freePort();
        const first = new PartcadViewerServer(port);
        const second = new PartcadViewerServer(port);
        try {
            await first.start();
            await second.start();
            const own = second.boundPort;
            first.dispose();
            await second.start();
            assert.strictEqual(second.boundPort, own);
        } finally {
            second.dispose();
            first.dispose();
        }
    });

    test('a window that listens on nothing says no port', async () => {
        const server = new PartcadViewerServer(await freePort());
        assert.strictEqual(server.boundPort, undefined);
        server.dispose();
    });
});

suite('What a window starts is told its port (#1150)', () => {
    test('a service process gets it in its environment', () => {
        assert.deepStrictEqual(withViewerPort({ A: 'b' }, 51234), { A: 'b', [VIEWER_PORT_ENV]: '51234' });
        // Over one it inherited: the window's own is the one it shows in.
        assert.strictEqual(withViewerPort({ [VIEWER_PORT_ENV]: '9137' }, 51234)[VIEWER_PORT_ENV], '51234');
        // And left as it is where the window listens on nothing.
        const env = { [VIEWER_PORT_ENV]: '9137' };
        assert.strictEqual(withViewerPort(env, undefined), env);
    });

    test('a connection to a service is told it, and nothing where there is none', async () => {
        const asked: [string, unknown][] = [];
        const connection = {
            sendRequest: (method: string, params: unknown) => {
                asked.push([method, params]);
                return Promise.resolve({ port: 51234 });
            },
        };
        await tellViewerPort(connection, 51234);
        assert.strictEqual(tellViewerPort(connection, undefined), undefined);
        assert.deepStrictEqual(asked, [[VIEWER_PORT_METHOD, { port: 51234 }]]);
    });

    test('the terminals get it, not persisted, and lose it once there is none', () => {
        const set = new Map<string, { value: string; options?: vscode.EnvironmentVariableMutatorOptions }>();
        const collection = {
            persistent: true,
            replace(variable: string, value: string, options?: vscode.EnvironmentVariableMutatorOptions) {
                set.set(variable, { value, options });
            },
            delete(variable: string) {
                set.delete(variable);
            },
        } as unknown as vscode.GlobalEnvironmentVariableCollection;

        advertiseViewerPort(collection, 51234);
        assert.strictEqual(collection.persistent, false);
        assert.strictEqual(set.get(VIEWER_PORT_ENV)?.value, '51234');
        assert.strictEqual(set.get(VIEWER_PORT_ENV)?.options?.applyAtProcessCreation, true);

        advertiseViewerPort(collection, undefined);
        assert.ok(!set.has(VIEWER_PORT_ENV));
    });
});
