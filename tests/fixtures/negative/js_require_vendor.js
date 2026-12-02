// Third-party vendor code containing require()
// Vendor scope must never produce a confirmed runtime blocker
(function (global) {
    var dep = typeof require === 'function' && require('some_module');
})(this);
