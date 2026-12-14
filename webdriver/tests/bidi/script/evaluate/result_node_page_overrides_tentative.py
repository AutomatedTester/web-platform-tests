import pytest
from webdriver.bidi.modules.script import ContextTarget, SerializationOptions

from ... import any_string, recursive_compare

pytestmark = pytest.mark.asyncio

# Replaces DOM getters and methods, and the Map methods, with versions that record any closed shadow root,
# or node inside one, that they are called with.
OVERRIDE_SCRIPT = """
    window.receivedClosedShadowTreeNodes = [];
    const getRootNode = Node.prototype.getRootNode;
    const record = (name, value) => {
        if (value instanceof Node && getRootNode.call(value) instanceof ShadowRoot)
            window.receivedClosedShadowTreeNodes.push(name);
    };

    for (const [prototype, names] of [
        [Node.prototype, ["childNodes", "nodeType", "nodeValue", "ownerDocument", "localName", "namespaceURI"]],
        [Element.prototype, ["attributes", "localName", "namespaceURI"]],
    ]) {
        for (const name of names) {
            const descriptor = Object.getOwnPropertyDescriptor(prototype, name);
            if (!descriptor)
                continue;
            Object.defineProperty(prototype, name, {
                get() {
                    record(name, this);
                    return descriptor.get.call(this);
                },
                configurable: true,
            });
        }
    }

    Node.prototype.getRootNode = function(options) {
        record("getRootNode", this);
        return getRootNode.call(this, options);
    };

    for (const name of ["get", "has", "set", "delete"]) {
        const method = Map.prototype[name];
        Map.prototype[name] = function(key, ...rest) {
            record(`Map.prototype.${name}`, key);
            return method.call(this, key, ...rest);
        };
    }
"""


async def test_closed_shadow_root_not_exposed_to_page_overrides(
    bidi_session, get_test_page, top_context
):
    await bidi_session.browsing_context.navigate(
        context=top_context["context"],
        url=get_test_page(shadow_root_mode="closed"),
        wait="complete",
    )

    await bidi_session.script.evaluate(
        expression=OVERRIDE_SCRIPT,
        target=ContextTarget(top_context["context"]),
        await_promise=False,
    )

    result = await bidi_session.script.evaluate(
        expression="""document.querySelector("#custom-element")""",
        target=ContextTarget(top_context["context"]),
        await_promise=False,
        serialization_options=SerializationOptions(
            max_dom_depth=None, include_shadow_tree="all"
        ),
    )

    recursive_compare({
        "type": "node",
        "sharedId": any_string,
        "value": {
            "localName": "custom-element",
            "nodeType": 1,
            "shadowRoot": {
                "type": "node",
                "sharedId": any_string,
                "value": {
                    "mode": "closed",
                    "nodeType": 11,
                },
            },
        },
    }, result)

    # Another command, which can look at the nodes that the previous one serialized.
    received = await bidi_session.script.evaluate(
        expression="window.receivedClosedShadowTreeNodes",
        target=ContextTarget(top_context["context"]),
        await_promise=False,
    )

    assert received == {"type": "array", "value": []}
