/**
 * Permission-aware action buttons of the list grids
 */

(function (window) {
    "use strict";

    // Must match Django PermissionLevel.NONE
    const NO_PERMISSION = 0;

    /**
     * Create permission-aware action buttons formatter for Grid.js
     *
     * @param {Object} urls - URL templates or functions for actions
     * @param {Array} actions - Array of action configurations
     * @param {Object} options - Additional options
     * @param {Object} permissions - Permission data for entities {entityId: permissionLevel}
     * @returns {Function} Grid.js formatter function
     */
    function permissionAwareActionFormatter(urls, actions, options = {}, permissions = {}) {
        return function (cell, row) {
            const id = options.idResolver ? options.idResolver(row) : cell;
            const userPermission = permissions[id] || NO_PERMISSION;

            // Debug logging - only log when permission is NONE (might indicate a problem)
            if (userPermission === NO_PERMISSION) {
                console.warn(
                    `[PermissionUtils.formatter] id=${id} has permission=NONE. Permissions object has ${
                        Object.keys(permissions).length
                    } keys. id in permissions: ${id in permissions}`
                );
            }

            return gridjs.html(
                window.GridActions.renderActionBar({
                    urls,
                    actions,
                    row,
                    id,
                    permissionLevel: userPermission,
                })
            );
        };
    }

    window.PermissionUtils = {
        permissionAwareActionFormatter: permissionAwareActionFormatter,
    };
})(window);
