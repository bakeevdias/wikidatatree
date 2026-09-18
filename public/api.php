<?php
/**
 * Wikidata PHP SQLite API
 * 
 * Endpoints:
 * - GET /api.php?action=search&q=text&limit=10
 * - GET /api.php?action=hierarchy&id=Q42&limit=10&fields=entity,parents&relations=subclass_of,part_of,instance_of
 * 
 * ID format: API accepts and returns Q-prefixed IDs (e.g. Q42),
 * but internally stores IDs as INTEGER (42). The 'Q' prefix is
 * stripped before DB queries and re-added on output.
 */

header('Content-Type: application/json');
header('Access-Control-Allow-Origin: *');

// Helper: strip leading Q/q from ID and return INTEGER
function qid_to_int($qid) {
    $qid = strtoupper(trim((string)$qid));
    if (strpos($qid, 'Q') === 0) {
        $qid = substr($qid, 1);
    }
    return (int)$qid;
}

// Helper: re-add Q prefix to INTEGER ID
function int_to_qid($id) {
    return 'Q' . ((int)$id);
}

// Database connection
try {
    $dbPath = __DIR__ . '/../data/subset_integer.sqlite';
    $pdo = new PDO('sqlite:' . $dbPath);
    $pdo->setAttribute(PDO::ATTR_ERRMODE, PDO::ERRMODE_EXCEPTION);
    $pdo->setAttribute(PDO::ATTR_DEFAULT_FETCH_MODE, PDO::FETCH_ASSOC);
} catch (PDOException $e) {
    http_response_code(500);
    die(json_encode(['error' => 'Database connection failed']));
}

$action = $_GET['action'] ?? '';

switch ($action) {
    case 'search':
        handleSearch($pdo);
        break;
    case 'hierarchy':
        handleHierarchy($pdo);
        break;
    default:
        http_response_code(400);
        echo json_encode(['error' => 'Invalid action. Use: search or hierarchy']);
}

/**
 * Endpoint 1: Text search in labels
 */
function handleSearch($pdo) {
    $query = $_GET['q'] ?? '';
    
    if (empty($query)) {
        http_response_code(400);
        echo json_encode(['error' => 'Missing query parameter: q']);
        return;
    }
    
    $query = trim($query);
    $query = str_replace(' ', '-', $query);
    $query = preg_replace('/[^A-Za-z0-9\\-]/', '', $query);
    $query = preg_replace('/-+/', ' ', $query);
    
    if (empty($query)) {
        http_response_code(400);
        echo json_encode(['error' => 'Invalid query']);
        return;
    }
    
    $limit = 100;
    if (isset($_GET['limit']) && ctype_digit($_GET['limit'])) {
        $limit = (int) $_GET['limit'];
    }
    
    $stmt = $pdo->prepare(
        "WITH hits AS (
            SELECT rowid
            FROM entity_text_fts
            WHERE entity_text_fts MATCH :match
            LIMIT :limit
        )
        SELECT id, label, description
        FROM hits
        JOIN entity_text_fts e ON e.rowid = hits.rowid
        ORDER BY
            (e.description IS NULL OR e.description = ''),
            (e.description GLOB '[0-9]*'),
            e.description COLLATE NOCASE,
            e.label COLLATE NOCASE
        LIMIT :limit"
    );
    $stmt->bindValue(':match', 'label:' . $query . '*', PDO::PARAM_STR);
    $stmt->bindValue(':limit', $limit, PDO::PARAM_INT);
    $stmt->execute();
    $results = $stmt->fetchAll();
    
    // Re-add Q prefix to integer IDs
    $formatted = [];
    foreach ($results as $row) {
        $formatted[] = [
            'id' => int_to_qid($row['id']),
            'label' => $row['label'],
            'description' => $row['description'],
        ];
    }
    echo json_encode($formatted);
}

/**
 * Endpoint 2: Get entity hierarchy
 * Returns parents and direct children, filtered by relation types.
 *
 * &relations=subclass_of,part_of,instance_of  (default: all three)
 */
function handleHierarchy($pdo) {
    $id = $_GET['id'] ?? '';
    if (empty($id)) {
        http_response_code(400);
        echo json_encode(['error' => 'Missing parameter: id']);
        return;
    }
    
    $int_id = qid_to_int($id);
    
    $limit = 500;
    if (isset($_GET['limit']) && ctype_digit($_GET['limit'])) {
        $limit = (int) $_GET['limit'];
    }
    
    $fields = ['entity', 'parents', 'children'];
    if (isset($_GET['fields'])) {
        $input_fields = explode(',', trim((string) $_GET['fields']));
        $input_fields = array_intersect($fields, $input_fields);
        $fields = empty($input_fields) ? $fields : $input_fields;
    }

    // Parse allowed relation types (default: all)
    $allowed_relations = ['subclass_of', 'part_of', 'instance_of'];
    if (isset($_GET['relations'])) {
        $input_relations = explode(',', trim((string) $_GET['relations']));
        $input_relations = array_intersect($allowed_relations, $input_relations);
        $allowed_relations = empty($input_relations) ? $allowed_relations : $input_relations;
    }

    $use_subclass  = in_array('subclass_of',  $allowed_relations, true);
    $use_part_of   = in_array('part_of',      $allowed_relations, true);
    $use_instance  = in_array('instance_of',  $allowed_relations, true);

    // Helper to re-add Q prefix to results
    $format_entities = function($entities) {
        return array_map(function($e) {
            $e['id'] = int_to_qid($e['id']);
            return $e;
        }, $entities);
    };

    if (in_array('entity', $fields, true)) {
        $stmt = $pdo->prepare(
            "SELECT t.id, t.label, t.description, d.has_child
            FROM (SELECT * FROM entity_text WHERE id = :id) t
            JOIN entity_data d ON d.id = t.id"
        );
        $stmt->execute(['id' => $int_id]);
        $entity = $stmt->fetch();
        
        if ($entity) {
            $entity['id'] = int_to_qid($entity['id']);
        }
    }

    if (in_array('parents', $fields, true)) {
        $parents = [];

        $stmt = $pdo->prepare(
            "SELECT t.id, t.label, t.description, 'subclass_of' as relation_type
            FROM (SELECT subclass_of FROM subclass_of WHERE id = :id LIMIT :limit) c
            JOIN entity_text t ON c.subclass_of = t.id
            ORDER BY t.label COLLATE NOCASE"
        );
        $stmt->execute(['id' => $int_id, 'limit' => $limit]);
        $parents = array_merge($parents, $format_entities($stmt->fetchAll()));

        $stmt = $pdo->prepare(
            "SELECT t.id, t.label, t.description, 'part_of' as relation_type
            FROM (SELECT part_of FROM part_of r WHERE id = :id LIMIT :limit) c
            JOIN entity_text t ON c.part_of = t.id
            ORDER BY t.label COLLATE NOCASE"
        );
        $stmt->execute(['id' => $int_id, 'limit' => $limit]);
        $parents = array_merge($parents, $format_entities($stmt->fetchAll()));

        $stmt = $pdo->prepare(
            "SELECT t.id, t.label, t.description, 'instance_of' as relation_type
            FROM (SELECT instance_of FROM instance_of r WHERE id = :id LIMIT :limit) c
            JOIN entity_text t ON c.instance_of = t.id
            ORDER BY t.label COLLATE NOCASE"
        );
        $stmt->execute(['id' => $int_id, 'limit' => $limit]);
        $parents = array_merge($parents, $format_entities($stmt->fetchAll()));
    }

    if (in_array('children', $fields, true)) {
        $children = [];

        if ($use_subclass) {
            $stmt = $pdo->prepare(
                "SELECT t.id, t.label, t.description, d.has_child, 'subclass_of' as relation_type
                FROM (SELECT id FROM subclass_of r WHERE subclass_of = :id LIMIT :limit) c
                JOIN entity_text t ON t.id = c.id
                JOIN entity_data d ON d.id = c.id
                ORDER BY t.label COLLATE NOCASE"
            );
            $stmt->execute(['id' => $int_id, 'limit' => $limit]);
            $children = array_merge($children, $format_entities($stmt->fetchAll()));
        }

        if ($use_part_of) {
            $stmt = $pdo->prepare(
                "SELECT t.id, t.label, t.description, d.has_child, 'part_of' as relation_type
                FROM (SELECT id FROM part_of r WHERE part_of = :id LIMIT :limit) c
                JOIN entity_text t ON t.id = c.id
                JOIN entity_data d ON d.id = c.id
                ORDER BY t.label COLLATE NOCASE"
            );
            $stmt->execute(['id' => $int_id, 'limit' => $limit]);
            $children = array_merge($children, $format_entities($stmt->fetchAll()));
        }

        if ($use_instance) {
            $stmt = $pdo->prepare(
                "SELECT t.id, t.label, t.description, d.has_child, 'instance_of' as relation_type
                FROM (SELECT id FROM instance_of r WHERE instance_of = :id LIMIT :limit) c
                JOIN entity_text t ON t.id = c.id
                JOIN entity_data d ON d.id = c.id
                ORDER BY t.label COLLATE NOCASE"
            );
            $stmt->execute(['id' => $int_id, 'limit' => $limit]);
            $children = array_merge($children, $format_entities($stmt->fetchAll()));
        }
    }

    $response = [];
    if (in_array('entity',   $fields, true)) $response['entity']   = $entity;
    if (in_array('parents',  $fields, true)) $response['parents']  = $parents;
    if (in_array('children', $fields, true)) $response['children'] = $children;
    echo json_encode($response);
}
?>
