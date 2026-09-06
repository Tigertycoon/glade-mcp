using System;
using System.IO;
using System.Security.Cryptography;
using System.Text;
using UnityEditor;
using UnityEngine;

namespace GladeAgenticAI.Bridge
{
    /// <summary>
    /// Stable project identity plus machine-local connection details for the
    /// Unity bridge. The project id is versionable; the port and access token
    /// live under UserSettings so separate checkouts can run simultaneously
    /// without committing machine-specific values or secrets.
    /// </summary>
    internal static class UnityBridgeProjectBinding
    {
        internal const int DefaultPort = 8765;
        internal const string ProjectIdHeader = "X-GladeKit-Project-Id";
        internal const string ProjectPathHeader = "X-GladeKit-Project-Path";

        private const int SchemaVersion = 1;
        private const string ProjectSettingsRelativePath = "ProjectSettings/GladeKitBridgeSettings.json";
        private const string LocalSettingsRelativePath = "UserSettings/GladeKitBridge.local.json";
        private static readonly object Sync = new object();

        [Serializable]
        private sealed class ProjectSettingsData
        {
            public int schemaVersion = SchemaVersion;
            public string projectId;
        }

        [Serializable]
        private sealed class LocalSettingsData
        {
            public int schemaVersion = SchemaVersion;
            public int port = DefaultPort;
            public string accessToken;
        }

        internal readonly struct Snapshot
        {
            internal Snapshot(string projectId, string projectPath, int port, string accessToken)
            {
                ProjectId = projectId;
                ProjectPath = projectPath;
                Port = port;
                AccessToken = accessToken;
            }

            internal string ProjectId { get; }
            internal string ProjectPath { get; }
            internal int Port { get; }
            internal string AccessToken { get; }
            internal string BaseUrl => $"http://localhost:{Port}/";
        }

        private static ProjectSettingsData _projectSettings;
        private static LocalSettingsData _localSettings;

        internal static Snapshot Current
        {
            get
            {
                lock (Sync)
                {
                    EnsureLoaded();
                    return new Snapshot(
                        _projectSettings.projectId,
                        ProjectRoot,
                        _localSettings.port,
                        _localSettings.accessToken);
                }
            }
        }

        internal static string ProjectSettingsPath => Path.Combine(ProjectRoot, ProjectSettingsRelativePath);
        internal static string LocalSettingsPath => Path.Combine(ProjectRoot, LocalSettingsRelativePath);

        private static string ProjectRoot => NormalizeProjectPath(Path.Combine(Application.dataPath, ".."));

        internal static bool IsValidPort(int port)
        {
            return port >= 1024 && port <= 65535;
        }

        internal static void SetPort(int port)
        {
            if (!IsValidPort(port))
                throw new ArgumentOutOfRangeException(nameof(port), "Bridge port must be between 1024 and 65535.");

            lock (Sync)
            {
                EnsureLoaded();
                if (_localSettings.port == port)
                    return;
                _localSettings.port = port;
                SaveJson(LocalSettingsPath, _localSettings);
            }
        }

        internal static void RegenerateAccessToken()
        {
            lock (Sync)
            {
                EnsureLoaded();
                _localSettings.accessToken = CreateAccessToken();
                SaveJson(LocalSettingsPath, _localSettings);
            }
        }

        /// <summary>
        /// Returns null when all binding headers match. A non-null value is a
        /// safe diagnostic reason and never contains the access token.
        /// </summary>
        internal static string GetAuthorizationFailure(
            string suppliedProjectId,
            string suppliedProjectPath,
            string authorizationHeader,
            string expectedProjectId,
            string expectedProjectPath,
            string expectedAccessToken)
        {
            if (string.IsNullOrWhiteSpace(suppliedProjectId))
                return "missing project id";
            if (!string.Equals(suppliedProjectId.Trim(), expectedProjectId, StringComparison.OrdinalIgnoreCase))
                return "project id mismatch";

            if (string.IsNullOrWhiteSpace(suppliedProjectPath))
                return "missing project path";
            try
            {
                if (!string.Equals(
                        NormalizeProjectPath(suppliedProjectPath),
                        NormalizeProjectPath(expectedProjectPath),
                        ProjectPathComparison))
                    return "project path mismatch";
            }
            catch
            {
                return "invalid project path";
            }

            const string bearerPrefix = "Bearer ";
            if (string.IsNullOrEmpty(authorizationHeader) ||
                !authorizationHeader.StartsWith(bearerPrefix, StringComparison.OrdinalIgnoreCase))
                return "missing bearer token";

            string suppliedToken = authorizationHeader.Substring(bearerPrefix.Length).Trim();
            if (!FixedTimeEquals(suppliedToken, expectedAccessToken))
                return "access token mismatch";

            return null;
        }

        internal static string NormalizeProjectPath(string path)
        {
            if (string.IsNullOrWhiteSpace(path))
                throw new ArgumentException("Project path is empty.", nameof(path));

            string fullPath = Path.GetFullPath(path.Trim());
            string root = Path.GetPathRoot(fullPath);
            while (fullPath.Length > (root?.Length ?? 0) &&
                   (fullPath.EndsWith(Path.DirectorySeparatorChar.ToString(), StringComparison.Ordinal) ||
                    fullPath.EndsWith(Path.AltDirectorySeparatorChar.ToString(), StringComparison.Ordinal)))
            {
                fullPath = fullPath.Substring(0, fullPath.Length - 1);
            }
            return fullPath;
        }

        private static StringComparison ProjectPathComparison =>
            Application.platform == RuntimePlatform.WindowsEditor
                ? StringComparison.OrdinalIgnoreCase
                : StringComparison.Ordinal;

        private static void EnsureLoaded()
        {
            if (_projectSettings != null && _localSettings != null)
                return;

            Directory.CreateDirectory(Path.GetDirectoryName(ProjectSettingsPath));
            Directory.CreateDirectory(Path.GetDirectoryName(LocalSettingsPath));

            if (File.Exists(ProjectSettingsPath))
            {
                _projectSettings = ReadJson<ProjectSettingsData>(ProjectSettingsPath);
                if (_projectSettings.schemaVersion != SchemaVersion ||
                    !Guid.TryParse(_projectSettings.projectId, out _))
                    throw new InvalidDataException($"Invalid GladeKit project settings: {ProjectSettingsPath}");
            }
            else
            {
                _projectSettings = new ProjectSettingsData
                {
                    projectId = Guid.NewGuid().ToString("D")
                };
                SaveJson(ProjectSettingsPath, _projectSettings);
            }

            if (File.Exists(LocalSettingsPath))
            {
                _localSettings = ReadJson<LocalSettingsData>(LocalSettingsPath);
                if (_localSettings.schemaVersion != SchemaVersion || !IsValidPort(_localSettings.port))
                    throw new InvalidDataException($"Invalid GladeKit local settings: {LocalSettingsPath}");
                if (string.IsNullOrWhiteSpace(_localSettings.accessToken))
                {
                    _localSettings.accessToken = CreateAccessToken();
                    SaveJson(LocalSettingsPath, _localSettings);
                }
            }
            else
            {
                _localSettings = new LocalSettingsData
                {
                    port = DefaultPort,
                    accessToken = CreateAccessToken()
                };
                SaveJson(LocalSettingsPath, _localSettings);
            }
        }

        private static T ReadJson<T>(string path) where T : class
        {
            try
            {
                T value = JsonUtility.FromJson<T>(File.ReadAllText(path, Encoding.UTF8));
                if (value == null)
                    throw new InvalidDataException("JSON contained no object.");
                return value;
            }
            catch (Exception e)
            {
                throw new InvalidDataException($"Could not read {path}: {e.Message}", e);
            }
        }

        private static void SaveJson<T>(string path, T value)
        {
            File.WriteAllText(path, JsonUtility.ToJson(value, true) + Environment.NewLine, new UTF8Encoding(false));
        }

        private static string CreateAccessToken()
        {
            var bytes = new byte[32];
            using (RandomNumberGenerator rng = RandomNumberGenerator.Create())
                rng.GetBytes(bytes);
            return Convert.ToBase64String(bytes);
        }

        private static bool FixedTimeEquals(string left, string right)
        {
            if (left == null || right == null)
                return false;

            byte[] leftBytes = Encoding.UTF8.GetBytes(left);
            byte[] rightBytes = Encoding.UTF8.GetBytes(right);
            int difference = leftBytes.Length ^ rightBytes.Length;
            int maxLength = Math.Max(leftBytes.Length, rightBytes.Length);
            for (int i = 0; i < maxLength; i++)
            {
                byte leftByte = i < leftBytes.Length ? leftBytes[i] : (byte)0;
                byte rightByte = i < rightBytes.Length ? rightBytes[i] : (byte)0;
                difference |= leftByte ^ rightByte;
            }
            return difference == 0;
        }
    }

    internal static class UnityBridgeSettingsProvider
    {
        private static int _draftPort;

        [SettingsProvider]
        internal static SettingsProvider CreateProvider()
        {
            var provider = new SettingsProvider("Project/GladeKit MCP Bridge", SettingsScope.Project)
            {
                label = "GladeKit MCP Bridge",
                activateHandler = (_, __) => _draftPort = UnityBridgeProjectBinding.Current.Port,
                guiHandler = _ => DrawSettings(),
                keywords = new System.Collections.Generic.HashSet<string>(new[]
                {
                    "GladeKit", "MCP", "bridge", "port", "project id", "token"
                })
            };
            return provider;
        }

        private static void DrawSettings()
        {
            UnityBridgeProjectBinding.Snapshot binding = UnityBridgeProjectBinding.Current;

            EditorGUILayout.HelpBox(
                "The project id is shared with the project. Port and token are machine-local under UserSettings.",
                MessageType.Info);

            EditorGUILayout.LabelField("Project ID", binding.ProjectId);
            EditorGUILayout.LabelField("Project Path", binding.ProjectPath);
            _draftPort = EditorGUILayout.IntField("Bridge Port", _draftPort);

            using (new EditorGUI.DisabledScope(
                       !UnityBridgeProjectBinding.IsValidPort(_draftPort) || _draftPort == binding.Port))
            {
                if (GUILayout.Button("Apply Port and Restart Bridge"))
                {
                    UnityBridgeProjectBinding.SetPort(_draftPort);
                    UnityBridgeServer.RestartServer();
                }
            }

            EditorGUILayout.Space();
            EditorGUILayout.LabelField("Access Token", "Stored locally (not shown)");
            using (new EditorGUILayout.HorizontalScope())
            {
                if (GUILayout.Button("Copy Token"))
                    EditorGUIUtility.systemCopyBuffer = binding.AccessToken;
                if (GUILayout.Button("Regenerate Token") &&
                    EditorUtility.DisplayDialog(
                        "Regenerate GladeKit token?",
                        "Existing MCP hosts for this project will be denied until they reload the local binding.",
                        "Regenerate",
                        "Cancel"))
                {
                    UnityBridgeProjectBinding.RegenerateAccessToken();
                }
            }

            EditorGUILayout.Space();
            EditorGUILayout.LabelField("Project settings", UnityBridgeProjectBinding.ProjectSettingsPath);
            EditorGUILayout.LabelField("Local settings", UnityBridgeProjectBinding.LocalSettingsPath);
        }
    }
}
